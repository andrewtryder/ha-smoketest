"""Exercise the exact in-container probe with a synthetic HA platform list."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from ha_smoketest import cli, config, reporting, runtime
from ha_smoketest.export import render_influx


class PlatformTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        ha = self.root / "homeassistant"
        ha.mkdir()
        (ha / "__init__.py").touch()
        (ha / "const.py").write_text(
            'from enum import Enum\nclass Platform(Enum):\n    SENSOR="sensor"\n    LOCK="lock"\n'
        )
        self.component = self.root / "custom_components/demo"
        self.component.mkdir(parents=True)
        (self.component / "__init__.py").write_text(
            "async def async_setup_entry(*args): raise AssertionError\n"
        )
        (self.component / "manifest.json").write_text('{"config_flow":true}')
        (self.component / "config_flow.py").touch()
        (self.component / "sensor.py").touch()
        (self.component / "lock").mkdir()
        (self.component / "lock/__init__.py").touch()
        (self.component / "helpers.py").write_text("raise AssertionError")
        docker = patch.object(runtime, "docker", side_effect=self.execute)
        docker.start()
        self.addCleanup(docker.stop)

    def execute(self, *args, timeout):
        return subprocess.run(
            [sys.executable, "-B", "-c", *args[-3:]], cwd=self.root,
            check=True, timeout=timeout, text=True, capture_output=True,
        ).stdout.strip()

    def test_module_discovery_requires_no_flow(self):
        spec = {"domain": "demo", "setup": "platform", "modules": ["sensor"]}
        row = reporting.new_result_row("owner/demo", "demo", "platform")
        ha = Mock()
        cli.check_entry(ha, "ha", spec, row, 5)
        ha.check.assert_not_called()
        self.assertEqual(row["status"], "PLATFORM_OK")
        self.assertEqual(row["diagnostics"]["modules"], ["config_flow", "lock", "sensor"])
        self.assertNotIn("entities_checked", row["diagnostics"])

    def test_broken_flow_missing_and_broken_platforms(self):
        for name in ("sensor", "config_flow"):
            path = self.component / f"{name}.py"
            path.write_text("raise RuntimeError('sensitive fixture')")
            self.assertIsNone(runtime.import_component("ha", "demo"))
            with self.assertRaises(reporting.Failure) as caught:
                runtime.import_component("ha", "demo", modules=[])
            self.assertEqual(caught.exception.details["module"], name)
            self.assertNotIn("sensitive", str(caught.exception))
            path.write_text("")
        with self.assertRaises(reporting.Failure) as caught:
            runtime.import_component("ha", "demo", modules=["button"])
        self.assertEqual(caught.exception.details["missing_module"], "custom_components.demo.button")

    def test_reject_invalid_plans(self):
        for extra in ("modules: [../sensor]", "modules: [sensor, sensor]", "modules: sensor",
                      "flow_steps: [{step: user}]", "expect: {min_entities: 1}"):
            p = self.root / "config.yaml"
            p.write_text(f"version: 1\nintegrations:\n  owner/demo:\n    domain: demo\n    setup: platform\n    {extra}\n")
            with self.assertRaises(config.Invalid):
                config.load(p)


class CoverageTests(unittest.TestCase):
    def test_separate_denominators_and_coverage(self):
        for level, field in reporting.SUCCESS_FIELDS.items():
            passed = reporting.PASSED[level]
            rates = []
            for status in (passed, "FAIL", passed, passed, "SKIPPED", "NOT_RUN"):
                row = reporting.new_result_row("owner/demo", "demo", level)
                row["status"] = status
                report = reporting.new_report(reporting.utc_now(), "circleci")
                code = int(status != passed)
                report.update(status="FAIL" if code else "PASS", exit_code=code,
                              results=[row], finished_at=reporting.iso_utc(reporting.utc_now()),
                              duration_seconds=1.0)
                run, result = render_influx(report).splitlines()
                self.assertIn(f"{level}_selected=1i", run)
                self.assertIn(f"{level}_passed={1-code}i", run)
                prom = reporting.render_prometheus(report)
                self.assertIn(f'ha_smoketest_run_{level}_selected{{environment="circleci"}} 1', prom)
                for candidate in reporting.SUCCESS_FIELDS.values():
                    expected = candidate == field and status in (passed, "FAIL")
                    self.assertEqual(f",{candidate}=" in result, expected)
                    self.assertEqual(f"ha_smoketest_{candidate}{{" in prom, expected)
                if status in (passed, "FAIL"):
                    rates.append(int(result.split(f",{field}=")[1][0]))
            self.assertEqual(sum(rates) / len(rates), 0.75)

    def test_legacy_ambiguous_failure_has_no_success_sample(self):
        report = dict(schema_version="1.0", environment="local", status="FAIL", exit_code=1,
                      finished_at="2026-01-01T00:00:00Z", duration_seconds=1.0,
                      results=[dict(domain="demo", status="FAIL", failure_category="download_failure")])
        self.assertNotIn("success=", render_influx(report))
        self.assertNotIn("ha_smoketest_success{", reporting.render_prometheus(report))
        report["results"][0]["failure_category"] = "import_failure"
        self.assertIn(",import_success=0i", render_influx(report))
