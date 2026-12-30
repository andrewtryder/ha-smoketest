"""Structured diagnostics, versioned summary JSON, and optional Prometheus metrics."""

from __future__ import annotations

from importlib import metadata
import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .entity_diagnostics import metrics as entity_metrics

SCHEMA_VERSION = "1.1"
RESULT_CODES = {"FAIL": 0, "PASS": 1, "SKIPPED": 2, "IMPORTED": 3, "NOT_RUN": 4, "PLATFORM_OK": 5}
PASSED = {"flow": "PASS", "platform": "PLATFORM_OK", "import": "IMPORTED"}
SUCCESS_FIELDS = {"flow": "success", "platform": "platform_success", "import": "import_success"}
ENTITY_COUNTS = ("total", "healthy", "unknown", "unavailable")


def entity_counts(row, *, limit=2**53):
    """Return only known counts, with expected unknowns included in the unknown bucket."""
    counts = {key: row["entities"][key] for key in ENTITY_COUNTS}
    expected = row.get("expected_unknown", 0)
    if (any(type(n) is not int or not 0 <= n <= limit for n in counts.values())
            or counts["total"] != counts["healthy"] + counts["unknown"] + counts["unavailable"]
            or type(expected) is not int or not 0 <= expected <= counts["unknown"]):
        raise ValueError("Inconsistent entity counts")
    return counts


def validate_matrix_reuse(rows):
    """Each reused result must identify the first run of the same image."""
    originals = {}
    targets = set()
    for row in rows:
        target = row["target"]
        if not isinstance(target, str) or not target or target in targets:
            raise ValueError("Invalid or duplicate matrix target")
        targets.add(target)
        digest = row.get("digest")
        reuse = row.get("reused_from")
        if digest is None and reuse is None:
            continue  # Image resolution can fail before the runner has a digest.
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError("Invalid matrix digest")
        original = originals.get(digest)
        if original is None:
            if reuse is not None:
                raise ValueError("Missing original matrix result")
            originals[digest] = row
        elif (reuse != original["target"] or row["status"] != original["status"]
              or row["exit_code"] != original["exit_code"]
              or row.get("homeassistant_version") != original.get("homeassistant_version")):
            raise ValueError("Inconsistent reused matrix result")


def check_type(row):
    """Keep the intended check even if staging failed before any module ran."""
    level = row.get("check_type")
    status = row["status"]
    if level is None:  # Schema 1.0 had no level. An early failure can be ambiguous.
        if status == "IMPORTED" or row.get("failure_category") == "import_failure":
            return "import"
        if status == "PASS" or row.get("config_entry_state") or row.get("diagnostics", {}).get("entities_checked"):
            return "flow"
        return None
    if level not in PASSED or status not in (PASSED[level], "FAIL", "SKIPPED", "NOT_RUN"):
        raise ValueError("Inconsistent check type and result")
    return level


def coverage(rows):
    """Selected and passed per level. Skips and infrastructure gaps remain visible."""
    counts = {k: {"selected": 0, "passed": 0} for k in PASSED}
    for row in rows:
        level = check_type(row)
        if level:
            counts[level]["selected"] += 1
            counts[level]["passed"] += int(row["status"] == PASSED[level])
    return counts


def coverage_fields(rows):
    for level, counts in coverage(rows).items():
        for key, value in counts.items():
            yield f"{level}_{key}", value


_SAFE_CODE_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_PROM_LAST_SUCCESS_RE = re.compile(
    r'^ha_smoketest_last_success_timestamp_seconds\{([^}]*)\}\s+([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)$'
)
_PROM_LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')


class Failure(Exception):
    """Structured, sanitized failure safe for console output and reports."""

    def __init__(
        self,
        category_or_reason: str,
        title: str | None = None,
        reason: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        if title is None and reason is None:
            # Backward-compatible single-argument construction.
            self.category = "config_flow_failure"
            self.title = category_or_reason
            self.reason = category_or_reason
        else:
            self.category = category_or_reason
            self.title = title or category_or_reason
            self.reason = reason or self.title
        self.details: dict[str, Any] = dict(details) if details else {}
        super().__init__(self.reason)


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Sanitized outcome of a single integration setup and readiness check."""

    config_entry_state: str
    setup_duration_seconds: float
    entities_total: int
    entities_healthy: int
    entities_unknown: int
    entities_unavailable: int
    required_entities: list[dict[str, Any]] = field(default_factory=list)
    expected_unknown: int = 0
    entity_diagnostics: dict[str, Any] | None = None
    entity_health: dict[str, str] | None = None


def safe_code(value: Any) -> str | None:
    """Return value only when it matches a safe identifier/code pattern."""
    if isinstance(value, str) and _SAFE_CODE_RE.fullmatch(value):
        return value
    return None


def utc_now() -> datetime:
    """Return the current UTC timestamp."""
    return datetime.now(timezone.utc)


def iso_utc(ts: datetime) -> str:
    """Format a UTC datetime as RFC 3339 / ISO-8601 with trailing Z."""
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def detect_environment(override: str | None = None) -> str:
    """Determine execution environment label without leaking host details."""
    if override:
        return override
    if os.environ.get("CIRCLECI", "").lower() == "true":
        return "circleci"
    if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
        return "github_actions"
    return "local"


def new_report(started_at: datetime, environment: str) -> dict[str, Any]:
    """Create an empty versioned run report."""
    try:
        runner_version = metadata.version("ha-smoketest")
    except metadata.PackageNotFoundError:
        runner_version = None
    return {
        "schema_version": SCHEMA_VERSION,
        "runner_version": runner_version,
        "run_id": str(uuid.uuid4()),
        "started_at": iso_utc(started_at),
        "finished_at": None,
        "duration_seconds": None,
        "environment": environment,
        "homeassistant_version": None,
        "phase": "preparation",
        "status": "ERROR",
        "exit_code": 2,
        "infrastructure_error": None,
        "results": [],
    }


def versions(report):
    """Only publish resolved, low-cardinality release numbers as labels."""
    runner, ha = report.get("runner_version"), report.get("homeassistant_version")
    if (isinstance(runner, str) and isinstance(ha, str)
            and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2}", runner)
            and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2}(?:b[0-9]{1,3}|\.dev[0-9]{1,8})?", ha)):
        return runner, ha
    return None


def new_result_row(repo: str, domain: str, level: str = "flow") -> dict[str, Any]:
    """Create a normalized per-integration result record."""
    return {
        "repo": repo,
        "check_type": level,
        "domain": domain,
        "release": None,
        "status": "NOT_RUN",
        "failure_category": None,
        "reason": "",
        "setup_duration_seconds": None,
        "duration_seconds": None,
        "config_entry_state": None,
        "entities": {
            "total": 0,
            "healthy": 0,
            "unknown": 0,
            "unavailable": 0,
        },
        "required_entities": [],
        "diagnostics": {},
    }


def phase_hint(phase):
    return {
        "integration staging": "Check checkout access and free space in the temporary directory.",
        "Docker startup": "Run ha-smoketest doctor and check the HA image tag and registry access.",
        "Home Assistant onboarding": "Check startup_timeout_seconds and Docker memory and networking.",
        "integration checks": "Run the failing integration alone with --only OWNER/REPO.",
        "log scan": "Check Docker engine connectivity and log access.",
        "Docker teardown": "Check Docker for leftover ha-smoketest containers and volumes.",
    }.get(phase, "Run ha-smoketest doctor to check local prerequisites.")


def hint(row):
    """Only fixed guidance goes into reports, never exception text or flow values."""
    diag = row["diagnostics"]
    module = diag.get("module")
    if row.get("failure_category") == "download_failure":
        if diag.get("http_status") == 404:
            return "Verify the public repository name and that the requested release exists."
        if diag.get("http_status") in (403, 429):
            return "Check GitHub access and rate limits before retrying."
        if diag.get("title") == "Invalid local component":
            return "Check local_path, manifest domain, __init__.py and symlinks with doctor."
    if module == "discovery":
        return "No platform or config flow found. Use --import-only for package checks."
    if module == "requirements":
        return "Check manifest requirements and their support for this Home Assistant Python version."
    return {
        "download_failure": "Check the release tag, component folder and manifest domain.",
        "import_failure": "Check imports and manifest requirements against this Home Assistant version.",
        "auth_failure": "Run check-env and verify test account access before attempting another login.",
        "unexpected_step": "Compare flow_steps with the current config flow, including optional steps.",
        "config_flow_failure": "Review the supplied flow steps and required fields.",
        "config_entry_setup_failure": "Check service availability and the integration setup dependencies.",
        "config_entry_setup_timeout": "Check service availability and the configured setup timeout.",
        "entity_readiness_timeout": "Verify expected entity IDs and the integration's first update interval.",
        "log_error": "Reproduce locally with the affected integration selected via --only.",
    }.get(row.get("failure_category"), "Check the Home Assistant version and container health.")


def format_result_block(row: dict[str, Any]) -> str:
    """Render one integration result with actionable, sanitized diagnostics."""
    domain = row["domain"]
    release = row.get("release") or "-"
    status = row["status"]
    header = f"{domain} {release} {status}"
    entities = row.get("entities") or {}
    healthy = entities.get("healthy", 0)
    total = entities.get("total", 0)

    if status == "PASS":
        message = f"{header} ({healthy}/{total} healthy entities)"
        if entities.get("unknown") and (detail := row.get("entity_diagnostics")):
            message += (f"\n  Unknown: {detail['optional']} optional, "
                        f"{detail['uninitialized']} uninitialized, {detail['unexpected']} unexpected")
        return message
    if status == "PLATFORM_OK":
        modules = ", ".join(row["diagnostics"]["modules"])
        return f"{header} ({modules}, setup not tested)"
    if status == "IMPORTED":
        return f"{header} ({row.get('reason') or 'setup not tested'})"
    if status == "SKIPPED":
        return f"{header} ({row.get('reason') or 'skipped'})"

    # FAIL or NOT_RUN: emit structured multi-line block.
    diag = row.get("diagnostics") or {}
    lines = [header]
    title = diag.get("title") or _default_title(row.get("failure_category"), status)
    lines.append(f"  Failure: {title}")

    reason = row.get("reason") or ""
    if "timeout_seconds" in diag:
        lines.append(f"  Timeout: {diag['timeout_seconds']} seconds")
    if row.get("config_entry_state"):
        lines.append(f"  Config entry: {row['config_entry_state']}")
    if diag.get("entities_checked"):
        lines.append(f"  Healthy entities: {healthy}/{total}")
        if (
            diag.get("min_entities_expected") is not None
            and healthy < diag["min_entities_expected"]
        ):
            lines.append(f"  Minimum required: {diag['min_entities_expected']}")

    failing_required = [
        req for req in (row.get("required_entities") or []) if not req.get("passed")
    ]
    for req in failing_required:
        lines.append(f"  Required entity: {req['entity_id']}")
        lines.append(f"  State: {req['state']}")

    if diag.get("log_error_count"):
        loggers = ", ".join(diag.get("log_error_loggers") or [])
        suffix = f" ({loggers})" if loggers else ""
        lines.append(f"  Log errors: {diag['log_error_count']}{suffix}")

    if reason and not _reason_redundant(row, title, failing_required):
        lines.append(f"  Details: {reason}")
    if diag.get("hint"):
        lines.append(f"  Try: {diag['hint']}")
    return "\n".join(lines)


def _default_title(category: str | None, status: str) -> str:
    titles = {
        "download_failure": "Integration download failure",
        "import_failure": "Import failure",
        "ha_startup_failure": "Home Assistant startup failure",
        "auth_failure": "Authentication failure",
        "unexpected_step": "Unexpected configuration step",
        "config_flow_failure": "Configuration flow failure",
        "config_entry_setup_failure": "Config entry setup failure",
        "config_entry_setup_timeout": "Config entry setup timeout",
        "entity_readiness_timeout": "Entity readiness timeout",
        "log_error": "Integration logged errors",
        "api_error": "Home Assistant API error",
    }
    if category in titles:
        return titles[category]
    return "Test not run" if status == "NOT_RUN" else "Integration check failed"


def _reason_redundant(
    row: dict[str, Any], title: str, failing_required: list[dict[str, Any]]
) -> bool:
    reason = row.get("reason") or ""
    if not reason or reason == title:
        return True
    category = row.get("failure_category")
    if category == "entity_readiness_timeout" and failing_required:
        return True
    if category == "log_error" and (row.get("diagnostics") or {}).get("log_error_count"):
        return True
    return False


def save_summary(report: dict[str, Any], folder: Path, *, filename="summary.json") -> Path:
    """Atomically write a JSON report inside folder."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=folder, delete=False
    ) as out:
        json.dump(report, out, indent=2)
        out.write("\n")
        tmp_name = out.name
    try:
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


def _escape_prom_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_prom_value(value: float | int) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def _parse_iso_epoch(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.timestamp()


def read_previous_last_success(path: Path) -> dict[tuple[str, str], float]:
    """Read prior last-success timestamps from an existing metrics.prom file."""
    previous: dict[tuple[str, str], float] = {}
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return previous
    for raw_line in content.splitlines():
        line = raw_line.strip()
        match = _PROM_LAST_SUCCESS_RE.match(line)
        if not match:
            continue
        labels = dict(_PROM_LABEL_RE.findall(match.group(1)))
        integration = labels.get("integration")
        environment = labels.get("environment")
        if not integration or not environment:
            continue
        try:
            previous[(integration, environment)] = float(match.group(2))
        except ValueError:
            continue
    return previous


def render_prometheus(
    report: dict[str, Any],
    previous_last_success: dict[tuple[str, str], float] | None = None,
) -> str:
    """Render report metrics in Prometheus text exposition format 0.0.4.

    Uses only stable, low-cardinality labels (integration, environment).
    Never emits credentials, entity IDs, run IDs, timestamps, or error text as labels.
    """
    env = str(report.get("environment") or "local")
    prior = previous_last_success or {}
    finish_epoch = _parse_iso_epoch(report.get("finished_at"))

    series: dict[str, tuple[str, list[str]]] = {
        "ha_smoketest_result": ("Outcome: 0 fail, 1 pass, 2 skipped, 3 imported, 4 not run, 5 platform OK.", []),
        "ha_smoketest_entities_unknown": ("Enabled entities with unknown state.", []),
        "ha_smoketest_run_exit_code": ("Run exit code: 0 OK, 1 check failure, 2 infrastructure error.", []),
        "ha_smoketest_success": (
            "Functional flow success (1=pass, 0=fail).",
            [],
        ),
        "ha_smoketest_import_success": ("Package import success (1=pass, 0=fail).", []),
        "ha_smoketest_platform_success": ("Platform import success (1=pass, 0=fail).", []),
        "ha_smoketest_skipped": (
            "Whether the integration smoke test was skipped (1=skipped, 0=otherwise).",
            [],
        ),
        "ha_smoketest_duration_seconds": (
            "Total duration of the integration smoke test in seconds.",
            [],
        ),
        "ha_smoketest_setup_duration_seconds": (
            "Duration from config flow start until config entry loaded in seconds.",
            [],
        ),
        "ha_smoketest_entities_total": (
            "Total enabled entities registered for the integration.",
            [],
        ),
        "ha_smoketest_entities_healthy": (
            "Count of enabled entities with healthy states.",
            [],
        ),
        "ha_smoketest_entities_unavailable": (
            "Count of enabled entities currently in the unavailable state.",
            [],
        ),
        "ha_smoketest_last_run_timestamp_seconds": (
            "Unix timestamp of the most recent PASS or FAIL smoke test execution.",
            [],
        ),
        "ha_smoketest_last_success_timestamp_seconds": (
            "Unix timestamp of the most recent passing smoke test execution.",
            [],
        ),
        "ha_smoketest_run_duration_seconds": (
            "Total execution duration of the ha-smoketest run in seconds.",
            [],
        ),
    }

    results = sorted(
        report.get("results") or [], key=lambda item: str(item.get("domain", ""))
    )
    esc_env = _escape_prom_label(env)

    for row in results:
        domain = str(row.get("domain") or "")
        if not domain:
            continue
        esc_domain = _escape_prom_label(domain)
        labels = f'integration="{esc_domain}",environment="{esc_env}"'
        status = row.get("status")
        is_skipped = status == "SKIPPED"
        level = check_type(row)
        is_pass = status == "PASS"
        series["ha_smoketest_result"][1].append(
            f"ha_smoketest_result{{{labels}}} {RESULT_CODES[status]}"
        )

        series["ha_smoketest_skipped"][1].append(
            f"ha_smoketest_skipped{{{labels}}} {1 if is_skipped else 0}"
        )

        if level and status in (PASSED[level], "FAIL"):
            metric = "ha_smoketest_" + SUCCESS_FIELDS[level]
            series[metric][1].append(f"{metric}{{{labels}}} {int(status != 'FAIL')}")
            if level == "flow" and finish_epoch is not None:
                series["ha_smoketest_last_run_timestamp_seconds"][1].append(
                    f"ha_smoketest_last_run_timestamp_seconds{{{labels}}} {_format_prom_value(finish_epoch)}"
                )

        if not is_skipped and row.get("duration_seconds") is not None:
            series["ha_smoketest_duration_seconds"][1].append(
                f"ha_smoketest_duration_seconds{{{labels}}} {_format_prom_value(float(row['duration_seconds']))}"
            )

        if row.get("setup_duration_seconds") is not None:
            series["ha_smoketest_setup_duration_seconds"][1].append(
                f"ha_smoketest_setup_duration_seconds{{{labels}}} {_format_prom_value(float(row['setup_duration_seconds']))}"
            )

        diag = row.get("diagnostics") or {}
        if diag.get("entities_checked"):
            entities = entity_counts(row)
            for key, count in entity_metrics(row).items():
                metric = "ha_smoketest_" + key
                description = ("Configured entity health code." if key.startswith("state_")
                               else "Count of entities by health classification.")
                series.setdefault(metric, (description, []))[1].append(f"{metric}{{{labels}}} {count}")
            for key, count in entities.items():
                metric = "ha_smoketest_entities_" + key
                series[metric][1].append(f"{metric}{{{labels}}} {count}")

        last_success: float | None = None
        if is_pass and finish_epoch is not None:
            last_success = finish_epoch
        elif level in (None, "flow") and (domain, env) in prior:
            last_success = prior[(domain, env)]
        if last_success is not None:
            series["ha_smoketest_last_success_timestamp_seconds"][1].append(
                f"ha_smoketest_last_success_timestamp_seconds{{{labels}}} {_format_prom_value(last_success)}"
            )

    if report.get("schema_version") == SCHEMA_VERSION:
        for key, value in coverage_fields(results):
            metric = f"ha_smoketest_run_{key}"
            series[metric] = (f"Run coverage for {key}.", [f'{metric}{{environment="{esc_env}"}} {value}'])

    if report.get("exit_code") is not None:
        series["ha_smoketest_run_exit_code"][1].append(
            f'ha_smoketest_run_exit_code{{environment="{esc_env}"}} {int(report["exit_code"])}'
        )

    if report.get("duration_seconds") is not None:
        series["ha_smoketest_run_duration_seconds"][1].append(
            f'ha_smoketest_run_duration_seconds{{environment="{esc_env}"}} {_format_prom_value(float(report["duration_seconds"]))}'
        )

    if pair := versions(report):
        runner, ha = pair
        series["ha_smoketest_build_info"] = ("Installed runner and resolved Home Assistant versions.", [
            f'ha_smoketest_build_info{{environment="{esc_env}",runner_version="{runner}",ha_version="{ha}"}} 1'
        ])

    blocks: list[str] = []
    for metric_name, (help_text, samples) in series.items():
        if not samples:
            continue
        lines = [
            f"# HELP {metric_name} {help_text}",
            f"# TYPE {metric_name} gauge",
            *samples,
        ]
        blocks.append("\n".join(lines))
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def write_prometheus(report: dict[str, Any], path: Path) -> Path:
    """Atomically write Prometheus exposition metrics while preserving last-success."""
    previous = read_previous_last_success(path)
    content = render_prometheus(report, previous_last_success=previous)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as out:
        out.write(content)
        tmp_name = out.name
    try:
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path
