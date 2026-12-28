"""No Docker, vendor accounts or previous CI artifacts required."""
from contextlib import chdir, nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ha_smoketest import cli, config, export, job_summary, junit, regression, reporting, runtime
from ha_smoketest.homeassistant import HomeAssistant


def report():
    obj = reporting.new_report(reporting.utc_now(), "local")
    obj.update(selection="full", status="PASS", exit_code=0, duration_seconds=3.1,
               runner_version="0.7.0", homeassistant_version="2026.12.3", homeassistant_target="stable",
               finished_at="2026-12-28T12:00:00Z")
    row = reporting.new_result_row("owner/demo", "demo")
    row.update(status="PASS", setup_duration_seconds=2,
               entities=dict(total=2, healthy=1, unknown=1, unavailable=0),
               diagnostics={"entities_checked": True, "note": "private-text"},
               entity_health={"a"*64: "healthy", "b"*64: "unknown"})
    obj["results"].append(row)
    return obj


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        self.text = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(self.text))
        self.path = Path("summary.json")
        self.baseline = regression.DEFAULT
        self.args = ["--input", str(self.path)]
        self.obj = report()
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.obj))

    def test_explicit_promotion_only(self):
        with patch.object(cli, "load", side_effect=AssertionError), patch.object(runtime, "docker", side_effect=AssertionError):
            self.assertEqual(cli.main(["baseline", *self.args]), 0)
            original = self.baseline.read_bytes()
            self.assertNotIn(b"private-text", original)
            self.assertEqual(cli.main(["compare", *self.args, "--fail-on-regression"]), 0)
            self.obj["results"][0]["setup_duration_seconds"] = 8
            self.save()
            self.assertEqual(cli.main(["compare", *self.args]), 0)
            self.assertEqual(cli.main(["compare", *self.args, "--fail-on-regression"]), 1)
            self.assertIn("setup_seconds", self.text.getvalue())
            self.assertEqual(cli.main(["baseline", *self.args]), 2)
            self.assertEqual(self.baseline.read_bytes(), original)
            self.assertEqual(cli.main(["baseline", *self.args, "--replace"]), 0)
            self.assertEqual(cli.main(["compare", *self.args, "--fail-on-regression"]), 0)

    def test_invalid_never_destroys_existing_baseline(self):
        regression.accept(self.obj, self.baseline, False)
        original = self.baseline.read_bytes()
        for edit in ({"selection": "partial"}, {"exit_code": 1, "status": "FAIL"}, {"results": []},
                     {"homeassistant_target": "beta"}, {"schema_version": "9.0"},
                     {"infrastructure_error": {"reason": "private-text"}}):
            self.obj = dict(report(), **edit)
            self.save()
            self.assertEqual(cli.main(["baseline", *self.args, "--replace"]), 2)
        for edit in ({"status": "SKIPPED"}, {"status": "NOT_RUN"}, {"status": "FAIL"},
                     {"setup_duration_seconds": float("nan")}, {"domain": "private-text\n"},
                     {"entity_health": {"secret": "raw-data"}}, {"entities": {"total": -1}}):
            self.obj = report()
            self.obj["results"][0].update(edit)
            self.save()
            self.assertEqual(cli.main(["baseline", *self.args, "--replace"]), 2)
        self.assertEqual(self.baseline.read_bytes(), original)
        self.assertNotIn("private-text", self.text.getvalue())
        self.baseline.write_text("unrelated")
        self.obj = report()
        self.save()
        self.assertEqual(cli.main(["baseline", *self.args, "--replace"]), 2)
        self.assertEqual(self.baseline.read_text(), "unrelated")

    def test_identical_counts_can_hide_replacements_and_state_changes(self):
        regression.accept(self.obj, self.baseline, False)
        before = regression.load(self.baseline)
        row = self.obj["results"][0]
        row.update(entity_health={"a"*64: "unknown", "c"*64: "healthy"})
        self.assertEqual({v["kind"] for v in regression.compare(before, self.obj)},
                         {"newly_unknown", "newly_missing"})
        row.pop("entity_health")
        with self.assertRaises(ValueError):
            regression.compare(before, self.obj)
        row.update(status="FAIL")
        self.assertEqual(regression.compare(before, self.obj)[0]["kind"], "check_failed")
        self.obj["results"] = []
        self.assertEqual(regression.compare(before, self.obj)[0]["kind"], "missing_integration")

    def test_counts_waiver_and_setup_noise(self):
        row = self.obj["results"][0]
        del row["entity_health"]
        regression.accept(self.obj, self.baseline, False)
        before = regression.load(self.baseline)
        row.update(entities=dict(total=2, healthy=0, unknown=2, unavailable=0),
                   expected_unknown=1, setup_duration_seconds=6.9)
        self.assertEqual(regression.compare(before, self.obj), [])
        row.update(expected_unknown=0)
        self.assertEqual({v["kind"] for v in regression.compare(before, self.obj)},
                         {"healthy_or_expected", "unexpected_unknown"})
        row.update(entities=dict(total=1, healthy=0, unknown=0, unavailable=1))
        self.assertEqual({v["kind"] for v in regression.compare(before, self.obj)},
                         {"total", "healthy_or_expected", "unavailable"})

    def test_real_readiness_uses_no_raw_values_or_ids(self):
        client = HomeAssistant("http://localhost")
        ids = ["sensor.private_name", "sensor.good"]
        registry = [{"config_entry_id": "x", "entity_id": key} for key in ids]
        spec = dict(domain="demo", expect=dict(min_entities=1, entity_ids=[], allow_unknown=ids[:1]),
                    _track_entities=True)
        with patch.object(client, "configure"), patch.object(client, "registry", return_value=registry), \
                patch.object(client, "call", side_effect=[[{"entry_id": "x", "state": "loaded"}],
                    [{"entity_id": ids[0], "state": "unknown"}, {"entity_id": ids[1], "state": "private-text"}]]):
            result = client.check(spec, 3)
        self.assertEqual((result.entities_healthy, result.entities_unknown, result.expected_unknown), (1, 1, 1))
        self.assertEqual(set(result.entity_health.values()), {"healthy", "expected"})
        self.assertNotIn("private", str(result))
        with self.assertRaises(config.Invalid):
            config.validate(dict(version=1, integrations={"owner/demo": dict(domain="demo",
                            expect=dict(entity_ids=ids, allow_unknown=ids))}), Path.cwd())

    def test_check_gate_works_for_imported_platforms(self):
        folder = Path("custom_components/demo")
        folder.mkdir(parents=True)
        (folder / "__init__.py").touch()
        (folder / "manifest.json").write_text('{"domain":"demo"}')
        output = Path("smoketest-results/summary.json")
        with patch.object(runtime, "container", side_effect=lambda *_: nullcontext(("mock", "http://localhost"))) as start, \
                patch.object(runtime, "scan_log_errors", return_value={}), patch.object(cli, "HomeAssistant") as ha, \
                patch.object(runtime, "import_component", return_value=["config_flow", "sensor"]) as probe:
            ha.return_value.onboard.return_value = "2026.12.3"
            self.assertEqual(cli.main(["check"]), 0)
            self.assertEqual(cli.main(["baseline", "--input", str(output)]), 0)
            args = ["check", "--baseline", str(self.baseline), "--clean-on-success"]
            self.assertEqual(cli.main([*args, "--ha", "beta"]), 2)
            self.assertEqual(start.call_count, 1)
            probe.return_value = ["sensor"]
            self.assertEqual(cli.main(args), 0)
            self.assertTrue(json.loads(output.read_text())["regressions"])
            self.assertEqual(cli.main([*args, "--fail-on-regression", "--junit"]), 1)
            data = json.loads(output.read_text())
            self.assertEqual(data["status"], "FAIL")
            self.assertEqual(data["results"][0]["status"], "PLATFORM_OK")
            self.assertIn("missing_modules", job_summary.render(data, "stable"))
            self.assertIn(b'type="regression"', junit.render(data, "stable"))
            ha.return_value.check.assert_not_called()

    def test_version_series_bounded_and_optional(self):
        influx = export.render_influx(self.obj)
        self.assertIn("runner_version=0.7.0,ha_version=2026.12.3 observed_timestamp_seconds=", influx)
        self.assertIn('runner_version="0.7.0",ha_version="2026.12.3"', reporting.render_prometheus(self.obj))
        for value in (None, "private", "1.2.3,evil=4", "1.2.3\n", ["1.2.3"]):
            self.obj["homeassistant_version"] = value
            self.assertNotIn("ha_smoketest_build", export.render_influx(self.obj))
            self.assertNotIn("ha_smoketest_build", reporting.render_prometheus(self.obj))
