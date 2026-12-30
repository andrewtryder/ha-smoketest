"""Exercise offline rendering with synthetic, deliberately hostile diagnostics."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ha_smoketest import cli, config, html_report, reporting, runtime


class HtmlTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        for module, name in ((runtime, "docker"), (runtime, "download"), (config, "load"),
                             (config, "dotenv_values")):
            self.enterContext(patch.object(module, name, side_effect=AssertionError))
        self.row = reporting.new_result_row("private/hidden", "garden", "flow")
        self.row.update(status="PASS", entities=dict(total=7, healthy=4, unknown=2, unavailable=1),
                        expected_unknown=1, duration_seconds=1.25)
        self.report = reporting.new_report(reporting.utc_now(), "local")
        self.report.update(homeassistant_target="stable", homeassistant_version="2026.12.4",
                           runner_version="0.9.0", status="PASS", exit_code=0, results=[self.row])

    def test_offline_regressions_and_entity_counts(self):
        self.report["regressions"] = [dict(domain="garden", kind="unexpected_unknown", previous=0, current=1)]
        source = Path("summary.json")
        source.write_text(json.dumps(self.report))
        self.assertEqual(cli.main(["report", str(source), "--results-dir", "copy"]), 0)
        html = Path("copy/report.html").read_text()
        for value in ("garden", "2026.12.4", "Runner 0.9.0", "Unexpected unknown", "4 healthy",
                      "2 unknown", "1 expected unknown", "1 unavailable", "1.25 s", "prefers-color-scheme",
                      "default-src 'none'", "viewport"):
            self.assertIn(value, html)
        self.assertNotIn("private/hidden", html)
        self.assertEqual(json.loads(source.read_text()), self.report)

    def test_private_fields_omitted_and_executable_markup_rejected(self):
        secret = '<script src="https://private.invalid">secret</script>'
        self.row.update(reason=secret, release=secret, entity_health={"PRIVATE": "healthy"},
                        required_entities=["PRIVATE"], entity_diagnostics={"observed": {"PRIVATE": 42}},
                        diagnostics={"title": secret, "hint": secret}, status="FAIL",
                        failure_category="auth_failure")
        self.report.update(homeassistant_version=secret, status="FAIL", exit_code=1)
        output = html_report.render(self.report)
        for value in ("PRIVATE", "<script", "private.invalid", "secret"):
            self.assertNotIn(value, output)
        self.assertIn("check-env", output)
        self.report["regressions"] = [dict(domain="garden", kind="check_failed", previous=secret, current="FAIL")]
        with self.assertRaises(ValueError):
            html_report.render(self.report)

    def test_invalid_input_preserves_existing_result(self):
        output = Path("report.html")
        output.write_text("keep")
        for data in ("PRIVATE", "{}", "null", '{"schema_version": 1, "targets": []}', " " * 8388609):
            Path("bad.json").write_text(data)
            self.assertEqual(cli.main(["report", "bad.json"]), 2)
            self.assertEqual(output.read_text(), "keep")
        self.assertNotIn("PRIVATE", self.err.getvalue())

    def test_matrix_overview_never_follows_target_paths(self):
        data = dict(schema_version=1, status="ERROR", exit_code=2, targets=[
            dict(target="../../PRIVATE", tag=None, status="ERROR", exit_code=2)])
        Path("matrix.json").write_text(json.dumps(data))
        self.assertEqual(cli.main(["report", "matrix.json"]), 0)
        output = Path("report.html").read_text()
        self.assertIn("Check GitHub release availability", output)
        self.assertNotIn("PRIVATE", output)

    def test_inconsistent_counts_preserve_existing_report(self):
        output = Path("report.html")
        output.write_text("keep")
        for change in ({"healthy": 8}, {"total": 0}, {"total": 7.0}, {"unavailable": True},
                       {"healthy": -1, "unknown": 7}, {"unknown": 0, "healthy": 6}):
            with self.subTest(change=change):
                row = dict(self.row, entities={**self.row["entities"], **change})
                Path("summary.json").write_text(json.dumps(dict(self.report, results=[row])))
                self.assertEqual(cli.main(["report", "summary.json"]), 2)
                self.assertEqual(output.read_text(), "keep")

    def test_matrix_reuse_must_match_original_result(self):
        original = dict(target="stable", tag="stable", status="FAIL", exit_code=1,
                        homeassistant_version="2026.12.4", digest="sha256:" + "a" * 64)
        alias = dict(original, target="beta", tag="beta", reused_from="stable")
        report = dict(schema_version=1, status="FAIL", exit_code=1, targets=[original, alias])
        path = Path("matrix.json")
        path.write_text(json.dumps(report))
        self.assertEqual(cli.main(["report", str(path)]), 0)
        output = Path("report.html")
        saved = output.read_bytes()
        self.assertIn(b"beta", saved)
        for change in ({"status": "PASS", "exit_code": 0}, {"digest": "sha256:" + "b" * 64},
                       {"digest": None}, {"homeassistant_version": "2026.12.5"},
                       {"reused_from": "missing"}, {"reused_from": "beta"}, {"target": "stable"},
                       {"reused_from": None}, {"exit_code": 0}):
            with self.subTest(change=change):
                report["targets"] = [original, {**alias, **change}]
                path.write_text(json.dumps(report))
                self.assertEqual(cli.main(["report", str(path)]), 2)
                self.assertEqual(output.read_bytes(), saved)

    def test_failure_during_replacement_removes_temporary_file(self):
        Path("report.html").write_text("original")
        with patch.object(html_report.os, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                html_report.write(self.report, Path("."))
        self.assertEqual(list(Path(".").iterdir()), [Path("report.html")])
        self.assertEqual(Path("report.html").read_text(), "original")

    def test_unknowns_visible_when_no_exception_matched(self):
        del self.row["expected_unknown"]
        output = html_report.render(self.report)
        self.assertIn("0 expected unknown · 2 unexpected unknown", output)
