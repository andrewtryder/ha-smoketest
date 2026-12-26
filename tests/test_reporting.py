"""Unit tests for versioned summary.json and optional Prometheus metrics."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ha_smoketest import cli, config, reporting


class ReportingTests(unittest.TestCase):
    def test_detect_environment(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(reporting.detect_environment(), "local")
        with patch.dict(os.environ, {"CIRCLECI": "true"}, clear=True):
            self.assertEqual(reporting.detect_environment(), "circleci")
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=True):
            self.assertEqual(reporting.detect_environment(), "github_actions")
        with patch.dict(os.environ, {"CIRCLECI": "true"}, clear=True):
            self.assertEqual(reporting.detect_environment("custom_env"), "custom_env")

    def test_prometheus_render_skips_failures_and_cardinality(self) -> None:
        report = {
            "schema_version": "1.0",
            "run_id": "run-abc-123",
            "started_at": "2026-12-25T12:00:00.000000Z",
            "finished_at": "2026-12-25T12:02:00.000000Z",
            "duration_seconds": 120.5,
            "environment": "circleci",
            "homeassistant_version": "2026.12.2",
            "results": [
                {
                    "repo": "owner/a",
                    "domain": "alpha",
                    "release": "v1.0.0",
                    "status": "PASS",
                    "failure_category": None,
                    "reason": "",
                    "setup_duration_seconds": 4.2,
                    "duration_seconds": 12.5,
                    "entities": {"total": 6, "healthy": 6, "unknown": 0, "unavailable": 0},
                    "required_entities": [
                        {"entity_id": "sensor.alpha_one", "state": "healthy", "passed": True}
                    ],
                    "diagnostics": {"entities_checked": True},
                },
                {
                    "repo": "owner/b",
                    "domain": "beta",
                    "release": "v2.0.0",
                    "status": "FAIL",
                    "failure_category": "entity_readiness_timeout",
                    "reason": "secret-like error detail",
                    "setup_duration_seconds": 5.0,
                    "duration_seconds": 180.0,
                    "entities": {"total": 4, "healthy": 2, "unknown": 1, "unavailable": 1},
                    "required_entities": [],
                    "diagnostics": {"entities_checked": True},
                },
                {
                    "repo": "owner/c",
                    "domain": "gamma",
                    "release": "v0.1.0",
                    "status": "SKIPPED",
                    "failure_category": None,
                    "reason": "missing environment variable SECRET_VAR",
                    "setup_duration_seconds": None,
                    "duration_seconds": 0.01,
                    "entities": {"total": 0, "healthy": 0, "unknown": 0, "unavailable": 0},
                    "required_entities": [],
                    "diagnostics": {},
                },
            ],
        }
        prior = {("beta", "circleci"): 1700000000.0}
        prom = reporting.render_prometheus(report, previous_last_success=prior)

        self.assertIn('ha_smoketest_success{integration="alpha",environment="circleci"} 1', prom)
        self.assertIn('ha_smoketest_success{integration="beta",environment="circleci"} 0', prom)
        self.assertNotIn('ha_smoketest_success{integration="gamma"', prom)
        self.assertIn('ha_smoketest_skipped{integration="gamma",environment="circleci"} 1', prom)
        self.assertIn('ha_smoketest_skipped{integration="alpha",environment="circleci"} 0', prom)
        self.assertIn(
            'ha_smoketest_entities_unavailable{integration="beta",environment="circleci"} 1', prom
        )
        self.assertIn(
            'ha_smoketest_last_success_timestamp_seconds{integration="beta",environment="circleci"} 1700000000',
            prom,
        )
        self.assertIn('ha_smoketest_run_duration_seconds{environment="circleci"} 120.5', prom)

        # Ensure forbidden high-cardinality/sensitive values never appear in metrics.
        for forbidden in (
            "run-abc-123",
            "sensor.alpha_one",
            "secret-like error detail",
            "SECRET_VAR",
        ):
            self.assertNotIn(forbidden, prom)

    def test_write_prometheus_atomic_and_preserves_last_success(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metrics" / "ha_smoketest.prom"
            first = {
                "environment": "local",
                "finished_at": "2026-12-25T10:00:00.000000Z",
                "duration_seconds": 30.0,
                "results": [
                    {
                        "domain": "demo",
                        "status": "PASS",
                        "setup_duration_seconds": 2.0,
                        "duration_seconds": 5.0,
                        "entities": {"total": 2, "healthy": 2, "unknown": 0, "unavailable": 0},
                        "diagnostics": {"entities_checked": True},
                    }
                ],
            }
            reporting.write_prometheus(first, path)
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o644)
            expected_ts = reporting.read_previous_last_success(path)[("demo", "local")]

            second = {
                "environment": "local",
                "finished_at": "2026-12-25T11:00:00.000000Z",
                "duration_seconds": 40.0,
                "results": [
                    {
                        "domain": "demo",
                        "status": "FAIL",
                        "setup_duration_seconds": 3.0,
                        "duration_seconds": 10.0,
                        "entities": {"total": 2, "healthy": 1, "unknown": 1, "unavailable": 0},
                        "diagnostics": {"entities_checked": True},
                    }
                ],
            }
            reporting.write_prometheus(second, path)
            preserved = reporting.read_previous_last_success(path)[("demo", "local")]
            self.assertEqual(preserved, expected_ts)

    def test_prometheus_is_optional(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "smoketest.yaml"
            cfg_path.write_text(
                "version: 1\nintegrations:\n  owner/demo:\n    domain: demo\n"
            )
            cfg = config.load(cfg_path)
            with patch.object(cli, "execute"):
                self.assertEqual(cli.run(cfg, Path(tmp)), 0)
            self.assertTrue((Path(tmp) / "smoketest-results/summary.json").exists())
            self.assertFalse((Path(tmp) / "smoketest-results/metrics.prom").exists())

    def test_cli_runner_environment_and_prometheus_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "smoketest.yaml"
            cfg_path.write_text(
                "version: 1\nrunner:\n  environment: local\n  prometheus_file: ./out/metrics.prom\n"
                "integrations:\n  owner/demo:\n    domain: demo\n"
            )
            cfg = config.load(cfg_path)
            self.assertEqual(cfg["runner"]["environment"], "local")
            self.assertEqual(
                cfg["runner"]["prometheus_file"], Path(tmp).resolve() / "out/metrics.prom"
            )


if __name__ == "__main__":
    unittest.main()
