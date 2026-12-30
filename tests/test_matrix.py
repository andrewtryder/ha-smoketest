"""Synthetic image and release responses. No daemon, network or credentials."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from ha_smoketest import cli, config, job_summary, runtime


def release(tag, preview=False):
    return {"tag_name": tag, "draft": False, "prerelease": preview}


class MatrixTests(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).resolve().parent / "fixtures/smoke_demo"
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(root))
        shutil.copytree(fixture, "custom_components/smoke_demo")
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        self.download = self.enterContext(patch.object(runtime, "download", return_value=json.dumps([
            release("2026.12.1"), release("2027.1.2"), release("2026.12.10"),
            release("2027.2.0b1"), release("2027.2.0", True), release("../private"),
        ])))
        self.docker = self.enterContext(patch.object(runtime, "docker", side_effect=self.command))
        self.ha = self.enterContext(patch.object(cli, "HomeAssistant")).return_value
        self.ha.onboard.return_value = "2027.1.2"
        self.enterContext(patch.object(runtime, "scan_log_errors", return_value={}))
        self.probe = self.enterContext(patch.object(runtime, "import_component", return_value=["sensor"]))
        self.path = Path("smoketest-results/matrix.json")

    @staticmethod
    def command(command, *args, **kwargs):
        if command == "pull":
            digit = "a" if args[0].endswith((":stable", ":beta")) else "b"
            return "Layers\nDigest: sha256:" + digit * 64 + "\nStatus: done"
        if command == "port":
            return "127.0.0.1:12345"
        return ""

    def test_default_matrix_reuses_only_matching_digest(self):
        with patch.object(config, "dotenv_values") as env:
            self.assertEqual(cli.main(["check", "--matrix", "--junit"]), 0)
            env.assert_not_called()
        self.ha.check.assert_not_called()
        rows = json.loads(self.path.read_text())["targets"]
        self.assertEqual([r["tag"] for r in rows], ["stable", "beta", "2026.12.10"])
        self.assertEqual([r["reused_from"] for r in rows], [None, "stable", None])
        self.assertEqual(rows[1]["homeassistant_version"], "2027.1.2")
        self.assertEqual(self.probe.call_count, 2)
        calls = [c.args for c in self.docker.call_args_list]
        self.assertEqual([c[1] for c in calls if c[0] == "pull"],
                         [runtime.HA_IMAGE + ":" + r["tag"] for r in rows])
        self.assertEqual([c[-1] for c in calls if c[0] == "create"],
                         [runtime.HA_IMAGE + "@sha256:" + d * 64 for d in "ab"])
        self.assertTrue((self.path.parent / "previous/junit.xml").exists())
        self.assertFalse((self.path.parent / "beta").exists())
        self.assertIn("beta | beta | 2027.1.2 | PASS | stable", job_summary.read_summary(self.path, ""))

    def test_alias_does_not_hide_failure_and_pinned_target_still_runs(self):
        self.probe.side_effect = [runtime.Failure("import_failure", "Failed", "Module"), ["sensor"]]
        self.assertEqual(cli.main(["check", "--matrix", "--ha", "stable", "--ha", "beta",
                                   "--ha", "2026.9.1"]), 1)
        self.download.assert_not_called()
        data = json.loads(self.path.read_text())
        rows = data["targets"]
        self.assertEqual([r["status"] for r in rows], ["FAIL", "FAIL", "PASS"])
        self.assertEqual(cli.main(["report", str(self.path)]), 0)
        rows[1].update(status="PASS", exit_code=0)
        self.path.write_text(json.dumps(data))
        self.assertIn("Report unavailable", job_summary.read_summary(self.path, ""))

    def test_lookup_and_pull_failures_are_isolated_and_redacted(self):
        self.download.return_value = json.dumps([release("2026.5.0"), release("2026.3.1")])
        original = self.command

        def broken(command, *args, **kwargs):
            if command == "pull" and args[0].endswith(":stable"):
                raise subprocess.TimeoutExpired("private", 1)
            return original(command, *args, **kwargs)

        self.docker.side_effect = broken
        self.assertEqual(cli.main(["check", "--matrix"]), 2)
        rows = json.loads(self.path.read_text())["targets"]
        self.assertEqual([r["status"] for r in rows], ["ERROR", "PASS", "ERROR"])
        self.assertNotIn("private", self.path.read_text() + self.err.getvalue() + self.out.getvalue())

    def test_invalid_digest_and_no_stale_result(self):
        self.docker.side_effect = None
        self.docker.return_value = "Digest: sha256:private"
        self.assertEqual(cli.main(["check", "--matrix", "--ha", "dev"]), 2)
        self.assertIsNone(json.loads(self.path.read_text())["targets"][0]["digest"])
        self.assertNotIn("private", self.err.getvalue() + self.out.getvalue())
        self.probe.assert_not_called()

    def test_dry_run_and_invalid_options_are_offline(self):
        self.assertEqual(cli.main(["check", "--matrix", "--dry-run"]), 0)
        for options in (["--baseline", "a"], ["--clean-on-success"], ["--ha", "../bad"], ["--ha", "matrix.json"],
                        ["--ha", "beta", "--ha", "BETA"]):
            self.assertEqual(cli.main(["check", "--matrix", *options]), 2)
        self.assertFalse(self.path.exists())
        self.download.assert_not_called()
        self.docker.assert_not_called()

    def test_interrupt_stops_early(self):
        self.probe.side_effect = KeyboardInterrupt
        self.assertEqual(cli.main(["check", "--matrix"]), 2)
        self.assertFalse(self.path.exists())
        self.download.assert_not_called()
        self.assertEqual(self.probe.call_count, 1)

    def test_opt_in_weekly_workflow(self):
        args = ["init", "--github-actions", "--weekly", "--action-ref", "a" * 40]
        self.assertEqual(cli.main(args), 0)
        self.assertEqual(cli.main(args), 2)
        workflow = Path(".github/workflows/ha-smoketest-weekly.yml").read_text()
        self.assertNotIn("secrets", workflow)
        doc = yaml.safe_load(workflow)
        self.assertEqual(set(doc["on"]), {"schedule", "workflow_dispatch"})
        self.assertEqual(doc["permissions"], {"contents": "read"})
        checkout, action = doc["jobs"]["platform"]["steps"]
        self.assertFalse(checkout["with"]["persist-credentials"])
        self.assertEqual(action["with"], {"matrix": "stable,beta,previous", "domain": "smoke_demo"})
        self.download.assert_not_called()
        self.docker.assert_not_called()

    def test_html_compares_all_targets_but_counts_each_execution_once(self):
        self.assertEqual(cli.main(["check", "--matrix", "--html"]), 0)
        report = (self.path.parent / "report.html").read_text()
        self.assertIn("Reused from", report)
        self.assertIn("beta", report)
        self.assertEqual(report.count("smoke_demo"), 2)
        self.assertEqual(self.probe.call_count, 2)
        self.assertFalse((self.path.parent / "beta").exists())
        self.assertEqual(cli.main(["check", "--matrix", "--ha", "report.html", "--html"]), 2)
        self.assertEqual((self.path.parent / "report.html").read_text(), report)
