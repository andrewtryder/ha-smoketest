"""The workflow generator and job summary are offline and platform-only."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import yaml

from ha_smoketest import cli, job_summary, project, reporting, runtime


class ActionsTests(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).resolve().parent / "fixtures/smoke_demo"
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(self.root))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(patch.object(runtime, "download", side_effect=AssertionError))
        self.enterContext(patch.object(runtime, "docker", side_effect=AssertionError))
        shutil.copytree(fixture, "custom_components/smoke_demo")
        self.path = Path(".github/workflows/ha-smoketest.yml")

    def generate(self, *args):
        return cli.main(["init", "--github-actions", *args])

    def test_checkout(self):
        Path("README.md").write_text("my readme")
        Path("smoketest.yaml").write_text("invalid")
        with patch.object(project.metadata, "version", return_value="0.6.0"):
            self.assertEqual(self.generate("--repo", "Owner/my-ha"), 0)
        self.assertEqual(Path("README.md").read_text(), "my readme")
        url = "https://github.com/Owner/my-ha/actions/workflows/ha-smoketest.yml"
        self.assertIn(f"\n[![HA compatibility]({url}/badge.svg?event=push)]({url})", self.out.getvalue())
        content = self.path.read_text()
        self.assertNotIn("secrets", content)
        doc = yaml.safe_load(content)
        self.assertEqual(set(doc["on"]), {"pull_request", "workflow_dispatch", "push"})
        self.assertEqual(doc["permissions"], {"contents": "read"})
        job = doc["jobs"]["platform"]
        self.assertIn("github.event.repository.default_branch", job["if"])
        self.assertEqual(job["strategy"], {"fail-fast": False, "matrix": {"ha": ["stable", "beta"]}})
        checkout, smoke = job["steps"]
        self.assertFalse(checkout["with"]["persist-credentials"])
        self.assertEqual(smoke["uses"], "andrewtryder/ha-smoketest@v0.6.0")
        self.assertEqual(smoke["with"], {"domain": "smoke_demo", "ha": "${{ matrix.ha }}"})

    def test_explicit_checkout_and_pin(self):
        path = Path("my checkout")
        path.mkdir()
        Path("custom_components").rename(path / "custom_components")
        (path / "custom_components/other").mkdir()
        (path / "custom_components/other/manifest.json").write_text("{}")
        self.assertEqual(self.generate("--output", str(path)), 2)
        sha = "b" * 40
        self.assertEqual(self.generate("--output", str(path), "--domain", "smoke_demo", "--action-ref", sha), 0)
        self.assertIn("ha-smoketest@" + sha, (path / self.path).read_text())
        self.assertIn("OWNER/REPO", self.out.getvalue())

    def test_bad_inputs_cannot_write(self):
        for args in (("Owner/name",), ("--domain", "unknown"), ("--repo", "a/b\nx"),
                     ("--action-ref", "main"), ("--action-ref", "a" * 40 + "\nx")):
            self.assertEqual(self.generate(*args), 2)
        self.assertEqual(cli.main(["init", "--repo", "a/b"]), 2)
        self.assertEqual(cli.main(["init"]), 2)
        self.assertFalse(Path(".github").exists())

    def test_preserve_existing_files_and_reject_links(self):
        target = self.root / "saved"
        target.mkdir()
        target_file = target / "config"
        target_file.write_text("preserve")
        for link in (Path(".github"), self.path.parent, self.path):
            link.parent.mkdir(exist_ok=True)
            link.symlink_to(target_file if link == self.path else target)
            self.assertEqual(self.generate(), 2)
            link.unlink()
            self.assertEqual(list(target.iterdir()), [target_file])
        self.path.write_text("hand edited")
        self.assertEqual(self.generate(), 2)
        self.assertEqual(self.path.read_text(), "hand edited")
        self.assertEqual(target_file.read_text(), "preserve")


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.row = reporting.new_result_row("local/demo", "demo", "platform")
        self.report = reporting.new_report(reporting.utc_now(), "github_actions")
        self.report.update(homeassistant_version="2026.12.3", results=[self.row])

    def test_actual_version_and_modules(self):
        self.report["status"] = "PASS"
        self.row.update(status="PLATFORM_OK", diagnostics={"modules": ["config_flow", "sensor"]})
        text = job_summary.render(self.report, "beta")
        for item in ("beta", "2026.12.3", "PLATFORM_OK", "config_flow", "sensor",
                     "ha-smoketest check --domain demo --ha beta"):
            self.assertIn(item, text)

    def test_fixed_hints_only(self):
        self.report["status"] = "FAIL"
        self.row.update(status="FAIL", failure_category="import_failure", reason="sensitive",
                        diagnostics={"module": "requirements", "error_type": "ImportError",
                                     "missing_module": "some.lib", "hint": "sensitive", "title": "sensitive"})
        text = job_summary.render(self.report, "stable")
        for item in ("requirements", "some.lib", "ImportError", "manifest requirements"):
            self.assertIn(item, text)
        self.assertNotIn("sensitive", text)

    def test_infrastructure_error_and_untrusted_fields(self):
        self.report.update(infrastructure_error={"reason": "sensitive"}, phase="Docker startup",
                           homeassistant_version="<img src=sensitive>")
        self.row.update(domain="`|sensitive", diagnostics={"modules": ["x\nsensitive"]})
        text = job_summary.render(self.report, "$(sensitive)")
        self.assertIn("ha-smoketest doctor", text)
        self.assertNotIn("sensitive", text)

    def test_missing_or_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary.json"
            for value in (None, "bad", json.dumps({"status": "PASS"})):
                if value:
                    path.write_text(value)
                self.assertIn("--dry-run", job_summary.read_summary(path, "stable"))
