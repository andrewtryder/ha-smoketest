"""Exercise the developer command without a Docker daemon or GitHub credentials."""

from contextlib import chdir, contextmanager, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from ha_smoketest import cli, config, runtime


def archive():
    data = BytesIO()
    with ZipFile(data, "w") as out:
        out.writestr("release/custom_components/widget/manifest.json", '{"domain":"widget"}')
        out.writestr("release/custom_components/widget/__init__.py", "")
        out.writestr("release/custom_components/widget/sensor.py", "")
        out.writestr("release/elsewhere/custom_components/ignore/manifest.json", "{}")
    return data.getvalue()


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(chdir(self.root))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        self.download = self.enterContext(patch.object(runtime, "download", side_effect=AssertionError))
        self.docker = self.enterContext(patch.object(runtime, "docker", side_effect=AssertionError))
        self.demo = self.component("demo")
        self.ha = self.enterContext(patch.object(cli, "HomeAssistant")).return_value
        self.ha.onboard.return_value = "test"
        self.enterContext(patch.object(runtime, "scan_log_errors", return_value={}))
        self.probe = self.enterContext(patch.object(runtime, "import_component", return_value=["sensor"]))
        self.roots = []
        self.versions = []
        self.contents = []

        @contextmanager
        def container(root, settings):
            self.roots.append(root)
            self.versions.append(settings["version"])
            self.contents.append(sorted(f.name for f in (root / "custom_components").rglob("*")))
            yield "test", "http://localhost"

        self.enterContext(patch.object(runtime, "container", side_effect=container))

    def component(self, domain):
        folder = self.root / "custom_components" / domain
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps({"domain": domain}))
        (folder / "__init__.py").touch()
        (folder / "sensor.py").touch()
        return folder

    def report(self, folder=""):
        return json.loads((self.root / "smoketest-results" / folder / "summary.json").read_text())

    def test_default_uses_working_tree_without_dotenv_or_yaml(self):
        Path("smoketest.yaml").write_text("bad configuration")
        (self.demo / ".env").write_text("sensitive")
        (self.demo / "secrets.yaml").touch()
        with patch.object(config, "dotenv_values") as dotenv:
            self.assertEqual(cli.main(["check", "--module", "sensor"]), 0)
            dotenv.assert_not_called()
        self.assertEqual(self.contents, [["__init__.py", "demo", "manifest.json", "sensor.py"]])
        self.assertEqual(self.versions, ["stable"])
        self.assertFalse(self.roots[0].exists())
        self.assertEqual(self.probe.call_args.kwargs["modules"], ["sensor"])
        self.ha.check.assert_not_called()
        self.download.assert_not_called()
        row, = self.report()["results"]
        self.assertEqual((row["status"], row["release"]), ("PLATFORM_OK", "local"))

    def test_multiple_requires_selection_and_dry_run_never_starts_ha(self):
        self.component("second")
        self.assertEqual(cli.main(["check"]), 2)
        self.assertIn("demo, second", self.err.getvalue())
        self.assertEqual(cli.main(["check", str(self.root), "--domain", "second", "--dry-run"]), 0)
        self.assertEqual(cli.main(["check", "--domain", "missing"]), 2)
        self.assertEqual(self.roots, [])
        self.assertFalse(Path("smoketest-results").exists())
        self.download.assert_not_called()

    def test_invalid_sources_and_paths_never_download(self):
        for options in (["--domain", "../demo"], ["--ha", "../beta"], ["--ha", "beta", "--ha", "beta"],
                        ["--github", "../repo"], ["--github", "org/demo@../v1"], ["some/path"]):
            with self.subTest(options=options):
                self.assertEqual(cli.main(["check", *options]), 2)
        manifest = self.demo / "manifest.json"
        for value in ('{"domain":"different"}', 'sensitive'):
            manifest.write_text(value)
            self.assertEqual(cli.main(["check"]), 2)
        manifest.unlink()
        manifest.symlink_to(self.demo / "__init__.py")
        self.assertEqual(cli.main(["check"]), 2)
        self.assertNotIn("sensitive", self.err.getvalue())
        self.assertFalse(self.roots)
        self.download.assert_not_called()

    def test_compare_same_release_and_preserve_failure(self):
        self.download.side_effect = [b'{"tag_name":"v1"}', archive()]
        self.probe.side_effect = [
            runtime.Failure("import_failure", "Import failure", "No modules", {"module": "discovery"}),
            ["sensor"],
        ]
        code = cli.main(["check", "--github", "org/different", "--ha", "stable", "--ha", "beta"])
        self.assertEqual(code, 1)
        self.assertEqual(self.download.call_count, 2)
        self.assertEqual(self.versions, ["stable", "beta"])
        self.assertEqual(len(set(self.roots)), 2)
        self.assertFalse(any(root.exists() for root in self.roots))
        row, = self.report("stable")["results"]
        self.assertEqual((row["repo"], row["domain"], row["release"]), ("org/different", "widget", "v1"))
        self.assertIn("--import-only", row["diagnostics"]["hint"])
        self.assertIn("stable FAIL  beta PASS", self.out.getvalue())
        self.assertEqual(self.report("beta")["status"], "PASS")

    def test_interrupt_stops_matrix(self):
        self.probe.side_effect = KeyboardInterrupt
        self.assertEqual(cli.main(["check", "--ha", "stable", "--ha", "beta"]), 2)
        self.assertEqual(self.versions, ["stable"])
        self.assertFalse(self.roots[0].exists())

    def test_import_only_and_explicit_output(self):
        self.assertEqual(cli.main(["check", "--import-only", "--results-dir", "out"]), 0)
        report = json.loads(Path("out/summary.json").read_text())
        self.assertEqual(report["results"][0]["status"], "IMPORTED")
        self.assertTrue(self.probe.call_args.kwargs["install_requirements"])

    def test_init_latest_tracks_updates_and_pin_stays_pinned(self):
        for ref, version in (("org/repo", "latest"), ("org/repo@v1", "v1")):
            self.download.side_effect = ([b'{"tag_name":"v1"}'] if version == "latest" else []) + [archive()]
            self.assertEqual(cli.main(["init", ref, "--output", version]), 0)
            spec = config.load(Path(version) / "checks.yaml")["integrations"]["org/repo"]
            self.assertEqual((spec["domain"], spec["version"]), ("widget", version))
        self.assertFalse(self.roots)

    def test_bad_releases_fail_before_docker(self):
        self.download.side_effect = [HTTPError("url", 404, "sensitive", None, None), b"sensitive"]
        self.assertEqual(cli.main(["init", "org/repo@v1"]), 2)
        self.assertIn("404", self.err.getvalue())
        self.assertFalse(Path("ha-checks").exists())
        self.assertEqual(cli.main(["check", "--github", "org/repo@v1"]), 2)
        self.assertNotIn("sensitive", self.err.getvalue())
        self.assertFalse(self.roots)

    def test_isolation_keeps_one_report_and_invokes_each_flow_once(self):
        self.component("second")
        Path("smoketest.yaml").write_text("""version: 1
integrations:
  org/a: {domain: demo, local_path: .}
  org/b: {domain: second, local_path: .}
""")
        self.ha.check.side_effect = runtime.Failure("auth_failure", "Authentication failed", "Rejected")
        self.assertEqual(cli.main(["run", "--isolate", "--ha", "beta"]), 1)
        self.assertEqual(self.versions, ["beta", "beta"])
        self.assertEqual(self.ha.check.call_count, 2)
        self.assertNotIn("second", self.contents[0])
        self.assertNotIn("demo", self.contents[1])
        self.assertEqual(len(self.report()["results"]), 2)
        self.assertIn("check-env", self.out.getvalue())

    def test_clean_pass_never_removes_existing_reports(self):
        self.assertEqual(cli.main(["check", "--clean-on-success"]), 0)
        folder = Path("smoketest-results")
        self.assertFalse(folder.exists())
        folder.mkdir()
        (folder / "summary.json").write_text("old")
        self.assertEqual(cli.main(["check", "--clean-on-success", "--junit"]), 0)
        self.assertEqual((folder / "summary.json").read_text(), "old")
        self.assertEqual(ET.parse(folder / "junit.xml").find("testcase").get("name"), "demo")

    def test_junit_per_target_preserves_failure_without_raw_output(self):
        self.probe.side_effect = [runtime.Failure("import_failure", "Failed", "PRIVATE"), ["sensor"]]
        args = ["check", "--ha", "stable", "--ha", "beta", "--clean-on-success", "--junit"]
        self.assertEqual(cli.main(args), 1)
        folder = Path("smoketest-results")
        junit = folder / "stable/junit.xml"
        self.assertNotIn("PRIVATE", junit.read_text())
        self.assertEqual(ET.parse(junit).getroot().get("failures"), "1")
        self.assertEqual(self.report("stable")["exit_code"], 1)
        self.assertFalse((folder / "beta/summary.json").exists())
        case = ET.parse(folder / "beta/junit.xml").find("testcase")
        self.assertIn("beta.platform", case.get("classname"))

    def test_runner_failure_and_skips(self):
        self.ha.onboard.side_effect = RuntimeError("PRIVATE")
        self.assertEqual(cli.main(["check", "--junit", "--clean-on-success"]), 2)
        junit = Path("smoketest-results/junit.xml")
        suite = ET.parse(junit).getroot()
        self.assertEqual([suite.get(k) for k in ("tests", "errors", "skipped")], ["2", "1", "1"])
        self.assertIn("startup_timeout_seconds", self.err.getvalue())
        self.assertNotIn("PRIVATE", junit.read_text())
        self.ha.onboard.side_effect = None
        self.ha.check.side_effect = config.Missing("UNSET")
        Path("smoketest.yaml").write_text("""version: 1
runner: {fail_on_skipped: false}
integrations:
  org/a: {domain: demo, local_path: .}
""")
        self.assertEqual(cli.main(["run", "--junit", "--clean-on-success"]), 0)
        self.assertEqual(self.report()["results"][0]["status"], "SKIPPED")
        self.assertEqual(ET.parse(junit).getroot().get("skipped"), "1")

    def test_junit_write_failure_retains_summary(self):
        path = Path("smoketest-results/junit.xml")
        path.mkdir(parents=True)
        self.assertEqual(cli.main(["check", "--junit", "--clean-on-success"]), 2)
        self.assertIn("Unable to write junit.xml", self.err.getvalue())
        self.assertEqual(self.report()["status"], "PASS")
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["junit.xml", "summary.json"])

    def test_html_is_opt_in_and_survives_clean_success(self):
        folder = Path("smoketest-results")
        self.assertEqual(cli.main(["check"]), 0)
        self.assertFalse((folder / "report.html").exists())
        self.assertEqual(cli.main(["check", "--html", "--clean-on-success", "--results-dir", "out"]), 0)
        self.assertFalse(Path("out/summary.json").exists())
        self.assertIn("PLATFORM_OK", Path("out/report.html").read_text())
        with self.assertRaises(SystemExit):
            cli.main(["check", "--dry-run", "--html"])

    def test_failed_and_successful_html_per_target(self):
        self.probe.side_effect = [runtime.Failure("import_failure", "Failed", "PRIVATE"), ["sensor"]]
        self.assertEqual(cli.main(["check", "--ha", "stable", "--ha", "beta", "--html", "--junit"]), 1)
        folder = Path("smoketest-results")
        first = (folder / "stable/report.html").read_text()
        self.assertIn("Check imports", first)
        self.assertNotIn("PRIVATE", first)
        self.assertIn("PLATFORM_OK", (folder / "beta/report.html").read_text())
        self.assertTrue((folder / "beta/junit.xml").exists())

    def test_html_directory_conflict_retains_json(self):
        Path("smoketest-results/report.html").mkdir(parents=True)
        self.assertEqual(cli.main(["check", "--html", "--clean-on-success"]), 2)
        self.assertEqual(self.report()["status"], "PASS")

    def test_html_output_cannot_replace_baseline_or_metrics(self):
        Path("smoketest.yaml").write_text("version: 1\nintegrations:\n  org/a: {domain: demo, local_path: .}\n")
        for flag in ("--baseline", "--prometheus-file"):
            self.assertEqual(cli.main(["run", "--html", flag, "smoketest-results/report.html"]), 2)
        self.assertFalse(self.roots)
