import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from ha_smoketest import cli, reporting
from ha_smoketest.export import render_influx


def summary(*statuses):
    report = reporting.new_report(reporting.utc_now(), "local")
    report.update(status="FAIL", exit_code=1, selection="full",
                  finished_at="2026-01-01T00:00:00.123456Z", duration_seconds=2.1)
    for i, status in enumerate(statuses):
        row = reporting.new_result_row("owner/private", f"demo_{i}")
        row.update(status=status, check_type="import" if status == "IMPORTED" else "flow", reason="secret", required_entities=[{"entity_id": "secret"}])
        report["results"].append(row)
    return report


class ExportTests(TestCase):
    def test_allowlist(self):
        report = summary("FAIL", "PASS", "SKIPPED", "IMPORTED", "NOT_RUN")
        row = report["results"][1]
        row["diagnostics"]["entities_checked"] = True
        row["entities"].update(total=4, healthy=3, unknown=1, private=5)
        row["setup_duration_seconds"] = 0.5
        output = render_influx(report, runner="ci", suite="weekly")
        self.assertNotRegex(output, "secret|private|owner|" + report["run_id"])
        run, *lines = output.splitlines()
        self.assertIn("runner=ci,suite=weekly,scope=full exit_code=1i", run)
        self.assertEqual({s.split()[-1] for s in [run, *lines]}, {"1767225600123456000"})
        for i, line in enumerate(lines):
            self.assertIn(f"integration=demo_{i} result={i}i", line)
            self.assertEqual(",success=" in line, i < 2)
            self.assertEqual(",import_success=" in line, i == 3)
            self.assertEqual("last_success_" in line, i == 1)
            self.assertEqual("entities_" in line, i == 1)
        self.assertIn("entities_unknown=1i", lines[1])
        self.assertIn("setup_duration_seconds=0.5", lines[1])
        prom = reporting.render_prometheus(report)
        self.assertEqual(prom.count("ha_smoketest_success{"), 2)
        self.assertEqual(prom.count("ha_smoketest_last_success_timestamp_seconds{"), 1)
        self.assertEqual(prom.count("ha_smoketest_result{"), 5)

    def test_skips_legacy_and_timeout_without_counts(self):
        report = summary("SKIPPED")
        del report["selection"]
        batch = render_influx(report)
        self.assertIn("scope=unknown", batch)
        self.assertNotIn("success=", batch)
        report = summary("FAIL")
        report["results"][0]["failure_category"] = "config_entry_setup_timeout"
        self.assertNotIn("entities_", render_influx(report))

    def test_reject_invalid_input_without_partial_output(self):
        with TemporaryDirectory() as folder:
            for change in ({"domain": "x\nsecret"}, {"domain": "demo_0"},
                           {"duration_seconds": float("nan")}, {"status": "secret"},
                           {"setup_duration_seconds": True}):
                report = summary("PASS", "FAIL")
                report["results"][1].update(change)
                path = reporting.save_summary(report, Path(folder))
                with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(cli.main(["export", "--input", str(path)]), 2)
                    self.assertEqual(out.getvalue(), "")
                    self.assertNotIn("secret", err.getvalue())

    def test_bad_tags_and_age(self):
        for kwargs in ({"suite": "x\n"}, {"environment": "prod,other=1"},
                       {"runner": ""}, {"app": "x y"}, {"max_age_seconds": 10}):
            report = summary("SKIPPED")
            report["finished_at"] = "2000-01-01T00:00:00Z"
            with self.assertRaises(ValueError):
                render_influx(report, **kwargs)

    def test_inconsistent_counts_reject_the_entire_batch(self):
        report = summary("PASS", "FAIL")
        row = report["results"][1]
        row["diagnostics"]["entities_checked"] = True
        with TemporaryDirectory() as folder:
            for healthy, expected in ((4, 0), (2, 0), (3, 1), (3, False)):
                with self.subTest(healthy=healthy, expected=expected):
                    row["entities"].update(total=3, healthy=healthy)
                    row["expected_unknown"] = expected
                    path = reporting.save_summary(report, Path(folder))
                    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                        self.assertEqual(cli.main(["export", "--input", str(path)]), 2)
                        self.assertEqual(out.getvalue(), "")
                    with self.assertRaises(ValueError):
                        reporting.render_prometheus(report)

    def test_startup_failure_and_offline_export(self):
        with TemporaryDirectory() as folder, mock.patch.object(cli.runtime, "install", return_value="v1"), \
                mock.patch.object(cli.runtime, "container", side_effect=OSError), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            args = ["run", "--config", "smoketest.example.yaml", "--results-dir", folder,
                    "--only", "andrewtryder/ha-eversource"]
            self.assertEqual(cli.main(args), 2)
            path = Path(folder) / "summary.json"
            self.assertEqual(json.loads(path.read_text())["phase"], "Docker startup")
            with mock.patch.object(cli, "load", side_effect=AssertionError), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["export", "--input", str(path)]), 0)
                self.assertIn("scope=partial exit_code=2i", out.getvalue())
                self.assertIn("result=4i", out.getvalue())
                self.assertNotIn("success=", out.getvalue())
