"""Unit tests for structured, sanitized failure diagnostics."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from ha_smoketest import cli, reporting, runtime
from ha_smoketest.homeassistant import Failure, HomeAssistant


class DiagnosticsTests(unittest.TestCase):
    def test_download_http_and_network_errors(self) -> None:
        spec = {"domain": "demo", "version": "v1.0.0"}
        with TemporaryDirectory() as tmp:
            err = HTTPError("https://example.com", 404, "Not Found", {}, None)
            with patch.object(runtime, "download", side_effect=err):
                with self.assertRaises(Failure) as ctx:
                    runtime.install("owner/repo", spec, Path(tmp))
            self.assertEqual(ctx.exception.category, "download_failure")
            self.assertEqual(ctx.exception.reason, "release HTTP 404")

            with patch.object(runtime, "download", side_effect=URLError("secret-url")):
                with self.assertRaises(Failure) as ctx:
                    runtime.install("owner/repo", spec, Path(tmp))
            self.assertEqual(ctx.exception.category, "download_failure")
            self.assertNotIn("secret-url", ctx.exception.reason)

    def test_import_failure_reports_sanitized_module(self) -> None:
        err = subprocess.CalledProcessError(
            1, "docker", output="ModuleNotFoundError:missing_dep\n", stderr="secret"
        )
        with patch.object(runtime, "docker", side_effect=err):
            with self.assertRaises(Failure) as ctx:
                runtime.import_component("container", "demo")
        self.assertEqual(ctx.exception.category, "import_failure")
        self.assertEqual(ctx.exception.reason, "Import failed (ModuleNotFoundError: missing_dep)")
        self.assertNotIn("secret", ctx.exception.reason)

    def test_ha_startup_timeout(self) -> None:
        ha = HomeAssistant("http://127.0.0.1:8123")
        with patch.object(ha, "call", side_effect=TimeoutError):
            with self.assertRaises(Failure) as ctx:
                ha.onboard(10)
        self.assertEqual(ctx.exception.category, "ha_startup_failure")
        self.assertEqual(ctx.exception.details["timeout_seconds"], 10)

    def test_auth_and_flow_failures(self) -> None:
        spec = {
            "domain": "demo",
            "flow_steps": [{"step": "user", "password": "${FAKE_PASS}"}],
            "expect": {"min_entities": 1, "entity_ids": []},
        }
        ha = HomeAssistant("http://127.0.0.1:8123")

        ha.call = Mock(return_value={"type": "form", "errors": {"base": "mfa_required"}})
        with self.assertRaises(Failure) as ctx:
            ha.configure(spec)
        self.assertEqual(ctx.exception.category, "auth_failure")
        self.assertIn("mfa_required", ctx.exception.reason)

        ha.call = Mock(return_value={"type": "abort", "reason": "already_configured"})
        with self.assertRaises(Failure) as ctx:
            ha.configure(spec)
        self.assertEqual(ctx.exception.category, "config_flow_failure")
        self.assertIn("already_configured", ctx.exception.reason)

        ha.call = Mock(return_value={"type": "form", "step_id": "surprise", "flow_id": "f1"})
        with self.assertRaises(Failure) as ctx:
            ha.configure(spec)
        self.assertEqual(ctx.exception.category, "unexpected_step")
        self.assertIn("surprise", ctx.exception.reason)

        ha.call = Mock(return_value={"type": "menu", "step_id": "user", "flow_id": "f1"})
        with self.assertRaises(Failure) as ctx:
            ha.configure(spec)
        self.assertEqual(ctx.exception.category, "unexpected_step")
        self.assertIn("form", ctx.exception.reason)
        self.assertIn("menu", ctx.exception.reason)

        ha.call = Mock(return_value={"type": "create_entry"})
        with self.assertRaises(Failure) as ctx:
            ha.configure(spec)
        self.assertEqual(ctx.exception.category, "unexpected_step")
        self.assertIn("user", ctx.exception.reason)

    def test_entry_setup_failure_and_retry_timeout_distinguished(self) -> None:
        spec = {"domain": "demo", "flow_steps": [], "expect": {"min_entities": 1, "entity_ids": []}}
        ha = HomeAssistant("http://127.0.0.1:8123")
        ha.configure = Mock()

        ha.call = Mock(return_value=[{"entry_id": "e1", "state": "setup_error"}])
        with self.assertRaises(Failure) as ctx:
            ha.check(spec, 5)
        self.assertEqual(ctx.exception.category, "config_entry_setup_failure")
        self.assertEqual(ctx.exception.details["config_entry_state"], "setup_error")

        ha.call = Mock(return_value=[{"entry_id": "e1", "state": "setup_retry"}])
        with (
            patch("ha_smoketest.homeassistant.time.sleep", side_effect=TimeoutError),
            self.assertRaises(Failure) as ctx,
        ):
            ha.check(spec, 180)
        self.assertEqual(ctx.exception.category, "config_entry_setup_timeout")
        self.assertEqual(ctx.exception.details["config_entry_state"], "setup_retry")
        self.assertIn("setup_retry", ctx.exception.reason)

    def test_entity_readiness_timeout_reports_unknown_unavailable_and_missing(self) -> None:
        spec = {
            "domain": "usccb_daily_readings",
            "flow_steps": [],
            "expect": {
                "min_entities": 1,
                "entity_ids": [
                    "sensor.usccb_daily_readings_gospel",
                    "sensor.usccb_daily_readings_psalm",
                    "sensor.usccb_daily_readings_missing",
                ],
            },
        }
        ha = HomeAssistant("http://127.0.0.1:8123")
        ha.configure = Mock()
        ha.registry = Mock(
            return_value=[
                {"config_entry_id": "e1", "entity_id": f"sensor.e{i}"} for i in range(6)
            ]
            + [
                {"config_entry_id": "e1", "entity_id": "sensor.usccb_daily_readings_gospel"},
                {"config_entry_id": "e1", "entity_id": "sensor.usccb_daily_readings_psalm"},
            ]
        )
        states = [{"entity_id": f"sensor.e{i}", "state": "sensitive-value"} for i in range(6)] + [
            {"entity_id": "sensor.usccb_daily_readings_gospel", "state": "unknown"},
            {"entity_id": "sensor.usccb_daily_readings_psalm", "state": "unavailable"},
        ]

        def fake_call(path, *args, **kwargs):
            if "config_entries/entry" in path:
                return [{"entry_id": "e1", "state": "loaded"}]
            return states

        ha.call = Mock(side_effect=fake_call)
        with (
            patch("ha_smoketest.homeassistant.time.sleep", side_effect=TimeoutError),
            self.assertRaises(Failure) as ctx,
        ):
            ha.check(spec, 180)
        exc = ctx.exception
        self.assertEqual(exc.category, "entity_readiness_timeout")
        self.assertEqual(exc.details["config_entry_state"], "loaded")
        self.assertEqual(exc.details["entities_healthy"], 6)
        self.assertEqual(exc.details["entities_total"], 8)
        self.assertEqual(exc.details["entities_unknown"], 1)
        self.assertEqual(exc.details["entities_unavailable"], 1)
        self.assertNotIn("sensitive-value", str(exc.details))
        required = {r["entity_id"]: r["state"] for r in exc.details["required_entities"]}
        self.assertEqual(
            required,
            {
                "sensor.usccb_daily_readings_gospel": "unknown",
                "sensor.usccb_daily_readings_psalm": "unavailable",
                "sensor.usccb_daily_readings_missing": "missing",
            },
        )

    def test_format_result_block_matches_desired_layout(self) -> None:
        row = reporting.new_result_row(
            "andrewtryder/ha-usccb-daily-readings", "usccb_daily_readings"
        )
        row["release"] = "v0.2.0"
        cli._apply_failure(
            row,
            Failure(
                "entity_readiness_timeout",
                "Entity readiness timeout",
                "Required entity sensor.usccb_daily_readings_gospel is unknown after 180s (4/6 healthy)",
                {
                    "timeout_seconds": 180,
                    "config_entry_state": "loaded",
                    "entities_checked": True,
                    "entities_total": 6,
                    "entities_healthy": 4,
                    "entities_unknown": 2,
                    "entities_unavailable": 0,
                    "required_entities": [
                        {
                            "entity_id": "sensor.usccb_daily_readings_gospel",
                            "state": "unknown",
                            "passed": False,
                        }
                    ],
                },
            ),
        )
        expected = "\n".join(
            [
                "usccb_daily_readings v0.2.0 FAIL",
                "  Failure: Entity readiness timeout",
                "  Timeout: 180 seconds",
                "  Config entry: loaded",
                "  Healthy entities: 4/6",
                "  Required entity: sensor.usccb_daily_readings_gospel",
                "  State: unknown",
            ]
        )
        self.assertEqual(reporting.format_result_block(row), expected)

    def test_scan_log_errors_omits_message_body(self) -> None:
        logs = (
            "2026-12-25 ERROR [custom_components.demo.api] token=super-secret-value\n"
            "2026-12-25 ERROR [custom_components.demo.coordinator] failed again\n"
            "2026-12-25 WARNING [custom_components.other.api] ignore warning\n"
        )
        with patch.object(runtime, "docker", return_value=logs):
            errors = runtime.scan_log_errors("container", ["demo", "other"])
        self.assertEqual(
            errors,
            {
                "demo": {
                    "count": 2,
                    "loggers": [
                        "custom_components.demo.api",
                        "custom_components.demo.coordinator",
                    ],
                }
            },
        )
        self.assertNotIn("super-secret-value", str(errors))


if __name__ == "__main__":
    unittest.main()
