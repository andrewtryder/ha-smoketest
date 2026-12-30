"""Render platform checks for GitHub's job summary, without log or exception text."""

import json
import re
import sys
from pathlib import Path

from . import reporting
from .config import TAG, matches


def code(value):
    token = reporting.safe_code(value)
    return f"`{token}`" if token else "—"


def render(report, target):
    target = target if matches(TAG, target) else None
    status = report["status"]
    if status not in ("PASS", "FAIL", "ERROR"):
        raise ValueError
    lines = [
        f"## Home Assistant · {code(target)} · {status}",
        "",
        f"Resolved version {code(report['homeassistant_version'])} · Platform imports only. "
        "Setup, authentication and entities were not tested.",
        "",
        "| Integration | Result | Imported modules |",
        "| --- | --- | --- |",
    ]
    guidance = []
    for row in report["results"]:
        if reporting.check_type(row) != "platform":
            raise ValueError
        diag = row["diagnostics"]
        modules = ", ".join(code(m) for m in diag.get("modules", [])) or "—"
        domain = code(row["domain"])
        lines.append(f"| {domain} | {code(row['status'])} | {modules} |")
        if row["status"] == "FAIL":
            details = [code(row.get("failure_category"))]
            for key in ("module", "error_type", "missing_module"):
                if reporting.safe_code(diag.get(key)):
                    details.append(f"{key.replace('_', ' ')} {code(diag[key])}")
            guidance.append(f"- {domain} · {' · '.join(details)}. {reporting.hint(row)}")
    if report.get("infrastructure_error"):
        guidance.append("- " + reporting.phase_hint(report["phase"]))
    if "regressions" in report:
        lines.extend(["", "### Regression signals", ""])
        if not report["regressions"]:
            lines.append("No changes detected.")
        for change in report["regressions"]:
            lines.append(f"- {code(change['domain'])} · {code(change['kind'])} "
                         f"{code(str(change['previous']))} → {code(str(change['current']))}")
    if guidance:
        lines.extend(["", "### What to check", "", *guidance])
    if len(report["results"]) == 1 and target:
        domain = report["results"][0]["domain"]
        if isinstance(domain, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", domain):
            lines.extend(["", "Run from the integration checkout", "",
                          "```sh", f"ha-smoketest check --domain {domain} --ha {target}", "```"])
    return "\n".join(lines) + "\n"


def read_summary(path, target):
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        if path.name == "matrix.json":
            from .matrix import render as render_matrix
            return render_matrix(report)
        return render(report, target)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ("## Home Assistant · Report unavailable\n\n"
                "Check the action logs and run `ha-smoketest check --dry-run` "
                "from the integration checkout to verify the path and domain.\n")


if __name__ == "__main__":
    print(read_summary(Path(sys.argv[1]), sys.argv[2]))
