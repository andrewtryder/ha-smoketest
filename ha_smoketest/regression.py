"""Portable, explicitly accepted baselines. No HA, credentials or network access."""

import argparse
import json
import math
import os
from pathlib import Path
import sys
import tempfile

from . import reporting
from .config import NAME, REPO, TAG, matches

DEFAULT = Path(".ha-smoketest/baseline.json")
COUNTS = ("total", "healthy", "unknown", "unavailable")
ERRORS = (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, RecursionError)


def require(test):
    if not test:
        raise ValueError("Invalid or incompatible regression data")


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def read(path):
    with path.open("rb") as stream:
        data = stream.read(8_388_609)
    require(len(data) <= 8_388_608)
    return json.loads(data, object_pairs_hook=unique)


def measurements(row):
    """Project only validated comparison data. Never copy diagnostics or state values."""
    level = reporting.check_type(row)
    require(level in reporting.PASSED and matches(REPO, row["repo"]))
    item = {"repo": row["repo"], "check_type": level, "status": row["status"]}
    if row["status"] != reporting.PASSED[level]:
        return item
    if level == "platform":
        modules = row["diagnostics"]["modules"]
        require(isinstance(modules, list) and 0 < len(modules) <= 128 and
                all(matches(NAME, m) and len(m) <= 64 for m in modules))
        item["diagnostics"] = {"modules": sorted(set(modules))}
    if level == "flow":
        counts = {k: row["entities"][k] for k in COUNTS}
        require(all(type(n) is int and 0 <= n <= 10**6 for n in counts.values()))
        require(counts["total"] == sum(counts[k] for k in COUNTS[1:]))
        allowed = row.get("expected_unknown", 0)
        require(type(allowed) is int and 0 <= allowed <= counts["unknown"])
        seconds = row["setup_duration_seconds"]
        require(type(seconds) in (float, int) and math.isfinite(seconds) and 0 <= seconds <= 86400)
        item.update(entities=counts, expected_unknown=allowed, setup_duration_seconds=seconds)
        if "entity_health" in row:
            states = row["entity_health"]
            require(isinstance(states, dict) and len(states) == counts["total"])
            require(all(matches("[0-9a-f]{64}", k) and v in ("healthy", "unknown", "unavailable", "expected")
                        for k, v in states.items()))
            for key, count in (("healthy", counts["healthy"]), ("expected", allowed),
                               ("unknown", counts["unknown"] - allowed), ("unavailable", counts["unavailable"])):
                require(sum(v == key for v in states.values()) == count)
            item["entity_health"] = states
    return item


def snapshot(report, *, accepting=False):
    require(report["schema_version"] == reporting.SCHEMA_VERSION and report["selection"] == "full")
    code = report["exit_code"]
    require(type(code) is int and code in (0, 1, 2) and report["status"] == ("PASS", "FAIL", "ERROR")[code])
    require(matches(TAG, report["homeassistant_target"]))
    require(isinstance(report["results"], list))
    if accepting:
        require(code == 0 and report["results"] and not report.get("infrastructure_error"))
    items = {}
    for row in report["results"]:
        domain = row["domain"]
        require(matches(NAME, domain) and domain not in items)
        item = measurements(row)
        if accepting:
            require(item["status"] == reporting.PASSED[item["check_type"]])
        items[domain] = item
    return items


def load(path, target=None):
    data = read(path)
    require(type(data["baseline_version"]) is int and data["baseline_version"] == 1)
    require(target is None or target == data["homeassistant_target"])
    return data["homeassistant_target"], snapshot(data, accepting=True)


def accept(report, path, replace):
    items = snapshot(report, accepting=True)
    target = report["homeassistant_target"]
    if path.is_symlink():
        raise ValueError
    if replace and path.exists():
        load(path, target)  # Never replace an unrelated file or another HA target.
    output = dict(baseline_version=1, schema_version=report["schema_version"],
                  homeassistant_target=target, status="PASS", exit_code=0, selection="full",
                  results=[dict(domain=k, **items[k]) for k in sorted(items)])
    payload = (json.dumps(output, sort_keys=True, indent=2) + "\n").encode()
    require(len(payload) <= 8_388_608)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_bytes(payload)
        if replace:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)  # Atomic create, even if another writer races us.
    finally:
        tmp.unlink(missing_ok=True)


def adjusted(row, key):
    """Tolerated unknowns affect only the regression comparison, never the raw totals."""
    adjustment = {"healthy": 1, "unknown": -1}.get(key, 0)
    return row["entities"][key] + adjustment * row["expected_unknown"]


def compare(previous, report):
    target, before = previous
    require(target == report["homeassistant_target"])
    after = snapshot(report)
    changes = []
    for domain, old in sorted(before.items()):
        new = after.get(domain)

        def add(kind, previous, current):
            changes.append(dict(domain=domain, kind=kind, previous=previous, current=current))

        if not new:
            add("missing_integration", 1, 0)
            continue
        require(new["repo"] == old["repo"])
        level = old["check_type"]
        if level != new["check_type"]:
            add("check_type_changed", level, new["check_type"])
        elif new["status"] != old["status"]:
            add("check_failed", old["status"], new["status"])
        elif level == "platform":
            modules = set(old["diagnostics"]["modules"])
            lost = modules.difference(new["diagnostics"]["modules"])
            if lost:
                add("missing_modules", len(modules), len(modules) - len(lost))
        elif level == "flow":
            if "entity_health" in old:
                require("entity_health" in new)
                states = new["entity_health"]
                for bucket in ("missing", "unknown", "unavailable"):
                    lost = sum(states.get(key, "missing") == bucket and value != bucket
                               for key, value in old["entity_health"].items())
                    if lost:
                        add("newly_" + bucket, 0, lost)
            for key in COUNTS:
                start, end = adjusted(old, key), adjusted(new, key)
                if (end < start if key in ("healthy", "total") else end > start):
                    add({"healthy": "healthy_or_expected", "unknown": "unexpected_unknown"}.get(key, key),
                        start, end)
            start, end = old["setup_duration_seconds"], new["setup_duration_seconds"]
            if end >= 2 * start and end - start >= 5:
                add("setup_seconds", start, end)
    return changes


def display(changes):
    print(f"Regression signals: {len(changes)}")
    for change in changes:
        print("{domain} {kind} {previous} -> {current}".format(**change))


def main(command, argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest " + command, description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="full summary.json")
    if command == "baseline":
        parser.add_argument("--output", type=Path, default=DEFAULT)
        parser.add_argument("--replace", action="store_true", help="explicitly update an accepted baseline")
    else:
        parser.add_argument("--baseline", type=Path, default=DEFAULT)
        parser.add_argument("--fail-on-regression", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = read(args.input)
        require("baseline_version" not in report)
        if command == "baseline":
            accept(report, args.output, args.replace)
            print("Accepted baseline.")
            return 0
        changes = compare(load(args.baseline), report)
        display(changes)
        return max(report["exit_code"], int(bool(changes) and args.fail_on_regression))
    except FileExistsError:
        print("Baseline exists. Review the changes before using --replace.", file=sys.stderr)
    except ERRORS:
        print("Cannot use report or baseline. Check files, full selection, HA target and tracking.", file=sys.stderr)
    return 2
