"""Offline export. No config, environment files, HTTP client or vendor access."""

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .entity_diagnostics import metrics as entity_metrics
from .reporting import PASSED, RESULT_CODES, SCHEMA_VERSION, SUCCESS_FIELDS, check_type, coverage_fields, versions


def identifier(value):
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", value):
        raise ValueError
    return value


def duration(value):
    if type(value) not in (float, int) or not math.isfinite(value) or not 0 <= value <= 2**53:
        raise ValueError
    return str(float(value))


def render_influx(report, *, runner=None, environment="test", suite="manual",
                  app="ha-smoketest", max_age_seconds=None):
    """Render one complete batch or reject it before writing anything."""
    if report["schema_version"] not in ("1.0", SCHEMA_VERSION):
        raise ValueError
    code = report["exit_code"]
    if type(code) is not int or code not in (0, 1, 2) or report["status"] != ("PASS", "FAIL", "ERROR")[code]:
        raise ValueError
    scope = report.get("selection", "unknown")
    if scope not in ("full", "partial", "unknown"):
        raise ValueError
    finished = datetime.fromisoformat(report["finished_at"])
    if finished.tzinfo is None:
        raise ValueError
    delta = finished - datetime(1970, 1, 1, tzinfo=timezone.utc)
    seconds = delta.days * 86400 + delta.seconds
    nanos = seconds * 10**9 + delta.microseconds * 1000
    if not 0 < nanos < 2**63:
        raise ValueError
    if max_age_seconds is not None:
        age = (datetime.now(timezone.utc) - finished).total_seconds()
        if max_age_seconds <= 0 or not -60 <= age <= max_age_seconds:
            raise ValueError

    source = report["environment"] if runner is None else runner
    tags = (f"app={identifier(app)},environment={identifier(environment)},"
            f"runner={identifier(source)},suite={identifier(suite)},scope={scope}")
    fields = (f"exit_code={code}i,completed_timestamp_seconds={seconds}i,"
              f'duration_seconds={duration(report["duration_seconds"])}')
    if report["schema_version"] == SCHEMA_VERSION:
        if any(not row.get("check_type") for row in report["results"]):
            raise ValueError
        fields += "".join(f",{key}={value}i" for key, value in coverage_fields(report["results"]))
    lines = [f"ha_smoketest_run,{tags} {fields} {nanos}"]
    seen = set()
    if not isinstance(report["results"], list) or (not report["results"] and code != 2):
        raise ValueError
    for row in report["results"]:
        domain = row["domain"]
        if not re.fullmatch("[a-z][a-z0-9_]{0,63}", domain) or domain in seen:
            raise ValueError
        seen.add(domain)
        result = RESULT_CODES[row["status"]]
        metrics = [f"result={result}i"]
        level = check_type(row)
        if level and row["status"] in (PASSED[level], "FAIL"):
            metrics.append(f"{SUCCESS_FIELDS[level]}={int(result != 0)}i")
        if result == 1:
            metrics.append(f"last_success_timestamp_seconds={seconds}i")
        for key in ("duration_seconds", "setup_duration_seconds"):
            if row.get(key) is not None:
                metrics.append(f"{key}={duration(row[key])}")
        if row.get("diagnostics", {}).get("entities_checked") is True:
            for key in ("total", "healthy", "unknown", "unavailable"):
                count = row["entities"][key]
                if type(count) is not int or not 0 <= count <= 2**53:
                    raise ValueError
                metrics.append(f"entities_{key}={count}i")
            if extra := entity_metrics(row):
                metrics.extend(f"{key}={value}i" for key, value in extra.items())
                metrics.append(f"health_observed_timestamp_seconds={seconds}i")
        lines.append(f"ha_smoketest,{tags},integration={domain} {','.join(metrics)} {nanos}")
    if pair := versions(report):
        runner_version, ha_version = pair
        lines.append(f"ha_smoketest_build,{tags},runner_version={runner_version},ha_version={ha_version} "
                     f"observed_timestamp_seconds={seconds}i {nanos}")
    return "\n".join(lines) + "\n"


def main(argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest export", description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="summary.json from one run")
    parser.add_argument("--format", choices=["influx"], default="influx")
    parser.add_argument("--app", default="ha-smoketest")
    parser.add_argument("--runner", help="defaults to the report's environment")
    parser.add_argument("--environment", default="test")
    parser.add_argument("--suite", default="manual")
    parser.add_argument("--max-age-seconds", type=int)
    args = vars(parser.parse_args(argv))
    path = args.pop("input")
    args.pop("format")
    try:
        content = render_influx(json.loads(path.read_text(encoding="utf-8")), **args)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        print("Cannot export missing, invalid or stale summary or invalid tags.", file=sys.stderr)
        return 2
    sys.stdout.write(content)
    return 0
