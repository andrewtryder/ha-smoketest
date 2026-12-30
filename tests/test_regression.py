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

    def test_bounded_unknown_diagnostics_and_tracking(self):
        client = HomeAssistant("http://localhost")
        states = {"sensor.level": "private-text", "sensor.private_optional": "unknown",
                  "event.private_motion": "unknown", "button.private_sync": "unknown",
                  "sensor.private_alarm": "unknown", "button.empty": "", "event.offline": "unavailable",
                  "binary_sensor.contact": "unknown", "light.test": "unknown"}
        ids = set(states) | {"event.missing"}
        probes = {"level": "sensor.level", "optional": "sensor.*_optional", "miss": "event.missing",
                  "sync": "button.*_sync", "offline": "event.offline", "empty": "button.empty"}
        spec = dict(domain="demo", setup="flow", _track_entities=True,
                    expect=dict(min_entities=1, entity_ids=[], allow_unknown=["sensor.*_optional"],
                                report_entities=probes))
        row = self.obj["results"][0]
        registry = [{"config_entry_id": "x", "entity_id": key} for key in ids]
        with patch.object(client, "configure"), patch.object(client, "registry", return_value=registry), \
                patch.object(client, "call", side_effect=[[{"entry_id": "x", "state": "loaded"}],
                    [{"entity_id": key, "state": value} for key, value in states.items()]]):
            cli.check_entry(client, "demo", spec, row, 3)
        self.assertEqual(row["entities"], dict(total=10, healthy=1, unknown=8, unavailable=1))
        self.assertEqual(row["expected_unknown"], 3)
        detail = row["entity_diagnostics"]
        self.assertEqual(detail["unknown_by_type"], dict(sensor=2, binary_sensor=1, event=2, button=2, other=1))
        self.assertEqual(detail["observed"], dict(level="healthy", optional="unknown", miss="missing",
                                                 sync="unknown", offline="unavailable", empty="empty"))
        self.assertIn("1 optional, 2 uninitialized, 5 unexpected", reporting.format_result_block(row))
        self.assertNotIn("private", json.dumps(row))
        influx = export.render_influx(self.obj)
        prom = reporting.render_prometheus(self.obj)
        for key, value in {"unknown_sensor": 2, "healthy_or_expected": 4, "unknown_unexpected": 5,
                           "entities_unknown": 8, "state_optional": 1, "state_miss": 3}.items():
            self.assertIn(f"{key}={value}i", influx)
            self.assertIn(f"ha_smoketest_{key}{{", prom)
        self.assertNotIn("private", influx + prom)
        regression.accept(self.obj, self.baseline, False)
        self.assertNotIn("state_optional", self.baseline.read_text())
        self.assertEqual(regression.compare(regression.load(self.baseline), self.obj), [])
        detail["observed"]["bad,field"] = "unknown"
        with self.assertRaises(ValueError):
            export.render_influx(self.obj)

    def test_probes_cannot_relax_readiness_or_choose_between_devices(self):
        client = HomeAssistant("http://localhost")
        ids = ["button.sync", "sensor.a_level", "sensor.b_level"]
        spec = dict(domain="demo", setup="flow", expect=dict(min_entities=1, entity_ids=["button.sync"],
                    report_entities={"sync": "button.sync", "level": "sensor.*_level"}))
        registry = [{"config_entry_id": "x", "entity_id": key} for key in ids]
        row = reporting.new_result_row("owner/demo", "demo")
        with patch.object(client, "configure"), patch.object(client, "registry", return_value=registry), \
                patch("ha_smoketest.homeassistant.time.sleep", side_effect=TimeoutError), \
                patch.object(client, "call", side_effect=[[{"entry_id": "x", "state": "loaded"}],
                    [{"entity_id": key, "state": "unknown"} for key in ids]]):
            cli.check_entry(client, "demo", spec, row, 3)
        self.assertEqual(row["failure_category"], "entity_readiness_timeout")
        self.assertEqual(row["entity_diagnostics"]["unexpected"], 3)
        self.assertEqual(row["entity_diagnostics"]["observed"]["level"], "ambiguous")
        for probes in ({"bad,alias": "sensor.a"}, {"level": "sensor.*"}, {"level": "sensor.a*"},
                       {"level": "${ENV}"}, [], {chr(97+i): "sensor.x" for i in range(17)}):
            with self.assertRaises(config.Invalid):
                config.validate(dict(version=1, integrations={"owner/demo": dict(domain="demo",
                                expect=dict(report_entities=probes))}), Path.cwd())

    def test_optional_selectors_require_one_enabled_entity(self):
        from ha_smoketest.entity_diagnostics import describe

        selector = "sensor.*_last_delivery"
        tank = "sensor.back_last_delivery"
        other = "sensor.front_last_delivery"
        expect = dict(entity_ids=[], allow_unknown=[selector], report_entities={"last": selector})
        plan = dict(version=1, integrations={"owner/demo": dict(domain="demo", expect=expect)})
        config.validate(plan, Path.cwd())
        for ids, states, observation, count in (
            ({tank}, {tank: "unknown", other: "unknown"}, "unknown", 1),
            ({tank, other}, {tank: "unknown", other: "ok"}, "ambiguous", 0),
            ({tank, other}, {tank: "unknown"}, "ambiguous", 0),
            ({tank}, {tank: "unavailable"}, "unavailable", 0),
            ({tank}, {tank: ""}, "empty", 0),
            ({tank}, {}, "missing", 0),
            ({"binary_sensor.back_last_delivery"}, {}, "missing", 0),
            (set(), {tank: "unknown"}, "missing", 0),
        ):
            with self.subTest(ids=ids, observation=observation):
                detail, expected = describe(ids, states, expect)
                self.assertEqual(detail["observed"]["last"], observation)
                self.assertEqual(detail["optional"], count)
                self.assertEqual(expected, {tank} if count else set())
        expect["allow_unknown"].append(tank)
        self.assertEqual(describe({tank}, {tank: "unknown"}, expect)[0]["optional"], 1)
        expect.update(allow_unknown=[selector], entity_ids=[tank])
        self.assertFalse(describe({tank}, {tank: "unknown"}, expect)[1])
        with self.assertRaises(config.Invalid):
            config.validate(plan, Path.cwd())

    def test_optional_selectors_reject_broad_or_malformed_patterns(self):
        for bad in ("*", "*.level", "sensor.*", "sensor.*_", "sensor.*_*", "sensor.a*", 3, None):
            with self.subTest(selector=bad), self.assertRaises(config.Invalid):
                config.validate(dict(version=1, integrations={"owner/demo": dict(
                    domain="demo", expect=dict(allow_unknown=[bad]))}), Path.cwd())

    def test_optional_selector_does_not_satisfy_minimum(self):
        client = HomeAssistant("http://localhost")
        eid = "sensor.tank_last_delivery"
        spec = dict(domain="demo", setup="flow", expect=dict(
            min_entities=1, entity_ids=[], allow_unknown=["sensor.*_last_delivery"]))
        registry = [{"config_entry_id": "x", "entity_id": eid}]
        row = reporting.new_result_row("owner/demo", "demo")
        with patch.object(client, "configure"), patch.object(client, "registry", return_value=registry), \
                patch("ha_smoketest.homeassistant.time.sleep", side_effect=TimeoutError), \
                patch.object(client, "call", side_effect=[[{"entry_id": "x", "state": "loaded"}],
                    [{"entity_id": eid, "state": "unknown"}]]):
            cli.check_entry(client, "demo", spec, row, 3)
        self.assertEqual(row["failure_category"], "entity_readiness_timeout")
        self.assertEqual(row["expected_unknown"], 1)
        self.assertEqual(row["entities"]["healthy"], 0)
