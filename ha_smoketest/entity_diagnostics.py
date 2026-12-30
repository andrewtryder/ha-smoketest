"""Bounded flow diagnostics. Never copy discovered names or state values."""

import re

TYPES = ("sensor", "binary_sensor", "button", "event", "other")
STATES = ("healthy", "unknown", "unavailable", "missing", "empty", "ambiguous")
ALIAS = r"[a-z][a-z_]{0,31}"
SELECTOR = r"[a-z][a-z0-9_]*\.(?:\*_)?[a-z0-9_]+"


def classify(raw_state, *, present):
    if not present:
        return "missing"
    if raw_state in ("unavailable", "unknown"):
        return raw_state
    if raw_state in ("", None):
        return "empty"
    return "healthy"


def matching_ids(selector, ids):
    """Match only within the supplied entry, independently of current states."""
    if "*" not in selector:
        return [selector] if selector in ids else []
    prefix, suffix = selector.split("*")
    return [eid for eid in ids if eid.startswith(prefix) and eid.endswith(suffix)]


def observe(selector, ids, states):
    matches = matching_ids(selector, ids)
    if len(matches) != 1:
        return "ambiguous" if matches else "missing"
    eid = matches[0]
    return classify(states.get(eid), present=eid in states)


def describe(ids, states, expect):
    allowed = set()
    for selector in expect.get("allow_unknown", []):
        matches = matching_ids(selector, ids)
        if len(matches) == 1:
            allowed.add(matches[0])
    required = set(expect["entity_ids"])
    by_type = dict.fromkeys(TYPES, 0)
    optional, idle = set(), set()
    for eid in ids:
        state = classify(states.get(eid), present=eid in states)
        if state in ("healthy", "unavailable"):
            continue
        kind = eid.partition(".")[0]
        by_type[kind if kind in TYPES else "other"] += 1
        if state == "unknown" and eid not in required:
            if eid in allowed:
                optional.add(eid)
            elif kind in ("event", "button"):
                idle.add(eid)
    expected = optional | idle
    return {
        "unknown_by_type": by_type,
        "optional": len(optional),
        "uninitialized": len(idle),
        "unexpected": sum(by_type.values()) - len(expected),
        "observed": {alias: observe(selector, ids, states)
                     for alias, selector in expect.get("report_entities", {}).items()},
    }, expected


def metrics(row):
    """Project only fixed counts and explicitly configured health aliases."""
    if "entity_diagnostics" not in row:
        return {}
    detail = row["entity_diagnostics"]
    fields = {"unknown_" + kind: detail["unknown_by_type"][kind] for kind in TYPES}
    fields.update({"unknown_" + key: detail[key] for key in ("optional", "uninitialized", "unexpected")})
    if any(type(n) is not int or not 0 <= n <= 2**53 for n in fields.values()):
        raise ValueError
    raw = row["entities"]
    expected = detail["optional"] + detail["uninitialized"]
    if (sum(fields["unknown_" + kind] for kind in TYPES) != raw["unknown"]
            or expected + detail["unexpected"] != raw["unknown"]
            or detail["uninitialized"] > fields["unknown_button"] + fields["unknown_event"]
            or expected != row.get("expected_unknown", 0)):
        raise ValueError
    fields["healthy_or_expected"] = raw["healthy"] + expected
    observed = detail["observed"]
    if not isinstance(observed, dict) or len(observed) > 16:
        raise ValueError
    for alias, state in observed.items():
        if not re.fullmatch(ALIAS, alias):
            raise ValueError
        fields["state_" + alias] = STATES.index(state)
    return fields
