"""Client for the short-lived HA instance, with no redirects or HTTP proxies."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from websockets.sync.client import connect

from .config import environment, payload
from .reporting import CheckResult, Failure, safe_code

__all__ = ["CheckResult", "Failure", "HomeAssistant"]

_UNHEALTHY_STATES = {"unavailable", "unknown", "", None}
_FAILED_ENTRY_STATES = {"setup_error", "failed_unload", "migration_error"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _classify_entity_state(raw_state: Any, *, present: bool) -> str:
    """Map raw Home Assistant entity state to a sanitized readiness bucket."""
    if not present:
        return "missing"
    if raw_state == "unavailable":
        return "unavailable"
    if raw_state == "unknown":
        return "unknown"
    if raw_state in ("", None):
        return "empty"
    return "healthy"


def _build_readiness_reason(
    timeout: int,
    healthy: int,
    total: int,
    min_entities: int,
    required_entities: list[dict[str, Any]],
) -> str:
    """Compose a concise, sanitized reason for an entity readiness timeout."""
    failing = [item for item in required_entities if not item["passed"]]
    if failing:
        first = failing[0]
        extra = f" (+{len(failing) - 1} more)" if len(failing) > 1 else ""
        return (
            f"Required entity {first['entity_id']} is {first['state']}{extra} "
            f"after {timeout}s ({healthy}/{total} healthy)"
        )
    if total == 0:
        return f"No enabled entities created after {timeout} seconds"
    return (
        f"Only {healthy}/{total} entities healthy "
        f"(minimum {min_entities}) after {timeout} seconds"
    )


class HomeAssistant:
    def __init__(self, url):
        self.url = url
        self.http = build_opener(ProxyHandler({}), NoRedirect())
        self.token = None
        self.deadline = 0

    def remaining(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    def call(self, path, body=None, *, form=False, timeout=None):
        req = Request(self.url + path)
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        if body is not None:
            if form:
                req.data = urlencode(body).encode()
                req.add_header("Content-Type", "application/x-www-form-urlencoded")
            else:
                req.data = json.dumps(body).encode()
                req.add_header("Content-Type", "application/json")
        with self.http.open(req, timeout=timeout or self.remaining()) as response:
            return json.load(response)

    def onboard(self, timeout):
        self.deadline = time.monotonic() + timeout
        try:
            while True:
                try:
                    steps = self.call(
                        "/api/onboarding", timeout=min(5, self.remaining())
                    )
                    if any(
                        step["step"] == "user" and not step["done"] for step in steps
                    ):
                        break
                except (URLError, OSError, ValueError):
                    pass
                time.sleep(min(1, self.remaining()))
            client = self.url + "/"
            account = self.call(
                "/api/onboarding/users",
                {
                    "client_id": client,
                    "name": "Smoke Test",
                    "username": "smoketest",
                    "password": secrets.token_urlsafe(32),
                    "language": "en",
                },
            )
            self.token = self.call(
                "/auth/token",
                {
                    "client_id": client,
                    "code": account["auth_code"],
                    "grant_type": "authorization_code",
                },
                form=True,
            )["access_token"]
            for step in steps:
                if step["done"] or step["step"] == "user":
                    continue
                if step["step"] == "integration":
                    self.call(
                        "/api/onboarding/integration",
                        {"client_id": client, "redirect_uri": client},
                    )
                elif step["step"] in ("core_config", "analytics"):
                    self.call("/api/onboarding/" + step["step"], {})
            return self.call("/api/config")["version"]
        except TimeoutError as exc:
            raise Failure(
                "ha_startup_failure",
                "Home Assistant startup timeout",
                f"Home Assistant did not become ready within {timeout} seconds",
                {"timeout_seconds": timeout},
            ) from exc
        except HTTPError as exc:
            raise Failure(
                "ha_startup_failure",
                "Home Assistant onboarding failed",
                f"Home Assistant onboarding HTTP {exc.code}",
                {"http_status": exc.code},
            ) from exc
        except (URLError, OSError, ValueError, KeyError) as exc:
            raise Failure(
                "ha_startup_failure",
                "Home Assistant startup failed",
                "Home Assistant onboarding returned an unexpected response",
            ) from exc

    def configure(self, spec):
        values = environment(spec)
        path = "/api/config/config_entries/flow"
        try:
            result = self.call(path, {"handler": spec["domain"]})
        except TimeoutError as exc:
            raise Failure(
                "config_flow_failure",
                "Configuration flow timeout",
                "Configuration flow timed out while starting",
            ) from exc
        steps = iter(spec["flow_steps"])
        while result["type"] != "create_entry":
            kind = result["type"]
            if kind == "abort":
                abort_code = safe_code(result.get("reason"))
                detail = f"Flow aborted ({abort_code})" if abort_code else "Flow aborted"
                details = {"abort_reason": abort_code} if abort_code else {}
                raise Failure(
                    "config_flow_failure",
                    "Configuration flow aborted",
                    detail,
                    details,
                )
            if result.get("errors"):
                errors = list(result["errors"].values())
                if "invalid_auth" in errors:
                    raise Failure(
                        "auth_failure",
                        "Authentication failed",
                        "Authentication failed (invalid_auth)",
                        {"error_code": "invalid_auth"},
                    )
                if "mfa_required" in errors:
                    raise Failure(
                        "auth_failure",
                        "Multi-factor authentication required",
                        "Multi-factor authentication required (mfa_required)",
                        {"error_code": "mfa_required"},
                    )
                if "cannot_connect" in errors:
                    raise Failure(
                        "config_flow_failure",
                        "Connection failed",
                        "Integration could not connect to service (cannot_connect)",
                        {"error_code": "cannot_connect"},
                    )
                if "rate_limited" in errors:
                    raise Failure(
                        "config_flow_failure",
                        "Rate limited",
                        "Service rate limited setup (rate_limited)",
                        {"error_code": "rate_limited"},
                    )
                codes = sorted({c for val in errors if (c := safe_code(val))})
                detail = (
                    f"Flow rejected input ({', '.join(codes)})"
                    if codes
                    else "Flow rejected input"
                )
                details = {"error_codes": codes} if codes else {}
                raise Failure(
                    "config_flow_failure",
                    "Configuration flow rejected input",
                    detail,
                    details,
                )
            if kind not in ("form", "menu"):
                safe_kind = safe_code(kind) or "unknown"
                raise Failure(
                    "config_flow_failure",
                    "Unsupported configuration flow step",
                    f"Unsupported flow type ({safe_kind})",
                    {"flow_type": safe_kind},
                )
            actual = safe_code(result.get("step_id")) or "unknown"
            for step in steps:
                if step["step"] == result.get("step_id"):
                    break
                if not step.get("optional"):
                    raise Failure(
                        "unexpected_step",
                        "Unexpected configuration step",
                        f"Expected step '{step['step']}', got '{actual}'",
                        {"expected_step": step["step"], "actual_step": actual},
                    )
            else:
                raise Failure(
                    "unexpected_step",
                    "Unconfigured configuration step",
                    f"Integration requested unconfigured step '{actual}'",
                    {"actual_step": actual},
                )
            expected_kind = "menu" if "menu" in step else "form"
            if (kind == "menu") != ("menu" in step):
                raise Failure(
                    "unexpected_step",
                    "Configuration step type mismatch",
                    f"Step '{step['step']}' expected {expected_kind}, got {kind}",
                    {
                        "step": step["step"],
                        "expected_type": expected_kind,
                        "actual_type": kind,
                    },
                )
            flow_id = result.get("flow_id")
            if not isinstance(flow_id, str) or not re.fullmatch(
                r"[a-zA-Z0-9_-]+", flow_id
            ):
                raise Failure(
                    "config_flow_failure",
                    "Invalid configuration flow identifier",
                    "invalid flow identifier",
                )
            try:
                result = self.call(path + "/" + flow_id, payload(step, values))
            except TimeoutError as exc:
                raise Failure(
                    "config_flow_failure",
                    "Configuration flow timeout",
                    f"Configuration flow timed out on step '{step['step']}'",
                    {"step": step["step"]},
                ) from exc
        missing = next((step for step in steps if not step.get("optional")), None)
        if missing is not None:
            raise Failure(
                "unexpected_step",
                "Required configuration step skipped",
                f"Required step '{missing['step']}' was not requested",
                {"expected_step": missing["step"]},
            )

    def registry(self):
        with connect(
            "ws" + self.url[4:] + "/api/websocket",
            proxy=None,
            open_timeout=self.remaining(),
            close_timeout=2,
            max_size=8 << 20,
        ) as ws:

            def receive():
                return json.loads(ws.recv(timeout=self.remaining()))

            if receive()["type"] != "auth_required":
                raise Failure("api_error", "WebSocket handshake failed", "websocket handshake")
            ws.send(json.dumps({"type": "auth", "access_token": self.token}))
            if receive()["type"] != "auth_ok":
                raise Failure("api_error", "WebSocket authentication failed", "websocket auth")
            ws.send(json.dumps({"id": 1, "type": "config/entity_registry/list"}))
            reply = receive()
            if not reply.get("success"):
                raise Failure("api_error", "Entity registry query failed", "entity registry")
            return reply["result"]

    def check(self, spec, timeout) -> CheckResult:
        start = time.monotonic()
        self.deadline = start + timeout
        try:
            self.configure(spec)
        except Failure as exc:
            exc.details.setdefault("timeout_seconds", timeout)
            raise
        except TimeoutError as exc:
            raise Failure(
                "config_flow_failure",
                "Configuration flow timeout",
                f"Configuration flow timed out after {timeout} seconds",
                {"timeout_seconds": timeout},
            ) from exc

        expected = spec["expect"]
        path = "/api/config/config_entries/entry?domain=" + spec["domain"]
        last_entry_state = "not_found"
        loaded_at: float | None = None
        last_counts = (0, 0, 0, 0)  # total, healthy, unknown, unavailable
        last_required: list[dict[str, Any]] = []
        entities_checked = False

        try:
            while True:
                entries = self.call(path)
                if len(entries) > 1:
                    raise Failure(
                        "config_entry_setup_failure",
                        "Ambiguous config entry",
                        f"Found {len(entries)} config entries for domain {spec['domain']}",
                        {
                            "config_entry_state": "ambiguous",
                            "setup_duration_seconds": round(time.monotonic() - start, 3),
                        },
                    )
                if entries:
                    entry = entries[0]
                    state = safe_code(entry.get("state")) or "unknown"
                    last_entry_state = state
                    if state in _FAILED_ENTRY_STATES:
                        raise Failure(
                            "config_entry_setup_failure",
                            "Config entry setup failed",
                            f"Config entry failed with state {state}",
                            {
                                "config_entry_state": state,
                                "setup_duration_seconds": round(
                                    time.monotonic() - start, 3
                                ),
                            },
                        )
                    if state == "loaded":
                        if loaded_at is None:
                            loaded_at = time.monotonic()
                        ids = {
                            item["entity_id"]
                            for item in self.registry()
                            if item.get("config_entry_id") == entry["entry_id"]
                            and not item.get("disabled_by")
                        }
                        state_by_id = {
                            item["entity_id"]: item.get("state")
                            for item in self.call("/api/states")
                        }
                        healthy = 0
                        unavailable = 0
                        unknown = 0
                        for eid in ids:
                            raw_state = state_by_id.get(eid)
                            if raw_state == "unavailable":
                                unavailable += 1
                            elif raw_state in _UNHEALTHY_STATES:
                                unknown += 1
                            else:
                                healthy += 1

                        required_results = [
                            {
                                "entity_id": eid,
                                "state": (
                                    bucket := _classify_entity_state(
                                        state_by_id.get(eid),
                                        present=eid in ids,
                                    )
                                ),
                                "passed": bucket == "healthy",
                            }
                            for eid in expected["entity_ids"]
                        ]

                        last_counts = (len(ids), healthy, unknown, unavailable)
                        last_required = required_results
                        entities_checked = True

                        if healthy >= expected["min_entities"] and all(
                            item["passed"] for item in required_results
                        ):
                            allowed = set(expected.get("allow_unknown", []))
                            tolerated = {eid for eid in ids & allowed if state_by_id.get(eid) == "unknown"}
                            health = None
                            if spec.get("_track_entities"):
                                health = {}
                                for eid in ids:
                                    state = _classify_entity_state(state_by_id.get(eid), present=True)
                                    if eid in tolerated:
                                        state = "expected"
                                    key = hashlib.sha256(eid.encode()).hexdigest()
                                    health[key] = "unknown" if state == "empty" else state
                            return CheckResult(
                                expected_unknown=len(tolerated),
                                entity_health=health,
                                config_entry_state="loaded",
                                setup_duration_seconds=round(loaded_at - start, 3),
                                entities_total=len(ids),
                                entities_healthy=healthy,
                                entities_unknown=unknown,
                                entities_unavailable=unavailable,
                                required_entities=required_results,
                            )
                time.sleep(min(2, self.remaining()))
        except TimeoutError:
            pass

        if last_entry_state != "loaded":
            if last_entry_state == "setup_retry":
                title = "Config entry setup timeout"
                reason = (
                    f"Config entry stuck retrying setup (setup_retry) "
                    f"after {timeout} seconds"
                )
            else:
                title = "Config entry setup timeout"
                reason = (
                    f"Config entry did not reach loaded state "
                    f"(last state: {last_entry_state}) after {timeout} seconds"
                )
            raise Failure(
                "config_entry_setup_timeout",
                title,
                reason,
                {
                    "timeout_seconds": timeout,
                    "config_entry_state": last_entry_state,
                    "setup_duration_seconds": round(time.monotonic() - start, 3),
                },
            )

        total, healthy, unknown, unavailable = last_counts
        reason = _build_readiness_reason(
            timeout, healthy, total, expected["min_entities"], last_required
        )
        raise Failure(
            "entity_readiness_timeout",
            "Entity readiness timeout",
            reason,
            {
                "timeout_seconds": timeout,
                "config_entry_state": "loaded",
                "setup_duration_seconds": round(
                    (loaded_at if loaded_at is not None else time.monotonic()) - start,
                    3,
                ),
                "entities_checked": entities_checked,
                "entities_total": total,
                "entities_healthy": healthy,
                "entities_unknown": unknown,
                "entities_unavailable": unavailable,
                "required_entities": last_required,
                "min_entities_expected": expected["min_entities"],
            },
        )
