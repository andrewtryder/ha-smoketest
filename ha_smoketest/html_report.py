"""Standalone reports from a small allowlist of fields. Never embed the source JSON."""

import argparse
from datetime import datetime, timezone
from html import escape
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

from . import reporting

ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError, RuntimeError)

CSS = """
:root{color-scheme:light dark;--page:#f3f6f8;--ink:#142d3b;--muted:#496172;
--surface:#fff;--line:#d9e3e8;--accent:#006d64;--ok:#006449;--okbg:#d9f6ec;
--bad:#ac3033;--badbg:#ffe6e5;--warn:#885008;--warnbg:#fff0cd}
@media(prefers-color-scheme:dark){:root{--page:#101b24;--surface:#192b37;--ink:#edf6fc;
--muted:#abc2d1;--line:#334b59;--accent:#64e4c9;--ok:#87e7c5;--okbg:#104b40;
--bad:#ffafae;--badbg:#512832;--warn:#ffd393;--warnbg:#523d21}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:15px/1.5 system-ui,sans-serif;
font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:1040px;margin:auto;padding:24px 32px 40px}
header,.title,.brand,.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.title,.row{justify-content:space-between}
header{padding-bottom:20px;border-bottom:1px solid var(--line)}
.brand{font-size:17px;letter-spacing:-.4px;font-weight:750}
svg{color:var(--accent)}h1,h2,p{margin:0}
.title{margin:28px 0 18px}
h1{font-size:clamp(26px,4vw,36px);letter-spacing:-1.2px;line-height:1.15}
h2{font-size:19px;letter-spacing:-.35px;margin:26px 0 10px}
small,footer,.note{color:var(--muted);font-size:13px;font-weight:450}
.stats,section{background:var(--surface);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))}
.stat{padding:18px 22px}.stat+.stat{border-left:1px solid var(--line)}
.stat strong{display:block;font-size:23px;line-height:1.3;letter-spacing:-.6px}
.pill{display:inline-block;padding:4px 10px;border-radius:8px;font-size:12px;
letter-spacing:.45px;font-weight:750;background:var(--warnbg);color:var(--warn)}
.pill:before{content:"";display:inline-block;background:currentColor;border-radius:50%;
width:7px;height:7px;margin-right:7px;vertical-align:1px}
.ok{background:var(--okbg);color:var(--ok)}.bad{background:var(--badbg);color:var(--bad)}
article{padding:17px 22px;break-inside:avoid}
article+article,tr+tr,tbody tr{border-top:1px solid var(--line)}
.row b{font-size:17px}p{margin-top:7px}.note{margin-top:10px}
.hint{border-left:3px solid var(--accent);padding-left:12px;margin-top:12px}
table{border-collapse:collapse;width:100%;text-align:left}
th,td{padding:13px 18px}th{color:var(--muted);font-size:13px;font-weight:600}
td:first-child{font-weight:650}
footer{margin-top:26px;padding-top:15px;border-top:1px solid var(--line)}
@media(max-width:700px){
main{padding:16px}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}
.stat,article{padding:14px}.stat:nth-child(3){border-left:none}.stat:nth-child(n+3){border-top:1px solid var(--line)}
table,tbody,tr{display:block}thead{position:absolute;clip-path:inset(100%)}
tr{padding:11px 14px}tbody tr:first-child{border:none}
td{display:flex;justify-content:space-between;text-align:right;gap:16px;padding:4px 0}
td:before{content:attr(data-label);color:var(--muted);font-weight:450;text-align:left}}
@media print{body,section,.stats{background:white;color:black}main{padding:0}
h2{break-after:avoid}tr{break-inside:avoid}.note,small,th,footer{color:#444}}
"""

LEVELS = {"platform": "Platform imports", "import": "Package import", "flow": "Setup flow"}
STATUS = ("PASS", "FAIL", "ERROR")
CHANGES = {
    "missing_integration", "check_type_changed", "check_failed", "missing_modules",
    "newly_missing", "newly_unknown", "newly_unavailable", "healthy_or_expected",
    "unexpected_unknown", "unavailable", "total", "setup_seconds",
}


def token(value):
    return escape(value) if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", value) else "—"


def number(value):
    if type(value) not in (int, float) or not 0 <= value <= 2**53 or not math.isfinite(value):
        raise ValueError
    return f"{value:.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


def duration(value):
    return "—" if value is None else number(value) + " s"


def badge(status):
    if status in reporting.PASSED.values():
        style = "ok"
    elif status in ("FAIL", "ERROR"):
        style = "bad"
    elif status in ("SKIPPED", "NOT_RUN"):
        style = "warn"
    else:
        raise ValueError
    return f'<span class="pill {style}">{escape(status)}</span>'


def table(labels, rows):
    header = "".join(f'<th scope="col">{label}</th>' for label in labels)
    body = []
    for values in rows:
        cells = "".join(f'<td data-label="{label}">{value}</td>'
                        for label, value in zip(labels, values, strict=True))
        body.append(f"<tr>{cells}</tr>")
    return f"<section><table><thead><tr>{header}</tr></thead><tbody>{''.join(body)}</tbody></table></section>"


def integration(row):
    level = reporting.check_type(row)
    status = row["status"]
    result = [f'<article><div class="row"><b>{token(row["domain"])}</b>{badge(status)}</div>',
              f'<small>{LEVELS[level]} · {token(row.get("release"))} · {duration(row.get("duration_seconds"))}</small>']
    counts = reporting.entity_counts(row) if level == "flow" else None
    if counts and (status == "PASS" or counts["total"]):
        result.append('<p>' + ' · '.join(f"{value} {key}" for key, value in counts.items()) + '</p>')
        if counts["unknown"] and "expected_unknown" in row:
            expected = row["expected_unknown"]
            result.append(f'<p class="note">{number(expected)} expected unknown · '
                          f'{number(counts["unknown"] - expected)} unexpected unknown</p>')
    elif status == "PLATFORM_OK":
        count = len(row["diagnostics"].get("modules", []))
        result.append(f'<p>{count} module{"s" if count != 1 else ""} imported</p>')
    if status == "FAIL":
        result.append(f'<p class="hint">{escape(reporting.hint(row))}</p>')
    elif status == "SKIPPED":
        result.append('<p class="hint">Review enabled checks and required inputs with check-env.</p>')
    return "".join(result) + "</article>"


def change_value(value):
    if isinstance(value, str):
        if value not in (*LEVELS, *reporting.RESULT_CODES):
            raise ValueError
        return escape(value)
    return number(value)


def details(report):
    rows = report["results"]
    parts = []
    if report.get("infrastructure_error"):
        hint = ("Check the baseline schema, target and integration selection."
                if report["infrastructure_error"].get("category") == "baseline_error"
                else reporting.phase_hint(report["phase"]))
        parts.append(f'<p class="hint">{escape(hint)}</p>')
    if rows:
        parts.append("<section>" + "".join(integration(row) for row in rows) + "</section>")
        if any(row["check_type"] != "flow" for row in rows):
            parts.append('<p class="note">Import checks do not verify account setup or live entities.</p>')
    if "regressions" in report:
        parts.append("<h2>Regression signals</h2>")
        changes = []
        for item in report["regressions"]:
            if item["kind"] not in CHANGES:
                raise ValueError
            changes.append((token(item["domain"]), item["kind"].replace("_", " ").capitalize(),
                            change_value(item["previous"]), change_value(item["current"])))
        parts.append(table(("Integration", "Signal", "Baseline", "Current"), changes)
                     if changes else "<p>No changes detected against the baseline.</p>")
    return "".join(parts)


def outcome(report):
    code = report["exit_code"]
    if type(code) is not int or code not in range(3) or report["status"] != STATUS[code]:
        raise ValueError
    return report["status"]


def single(report):
    rows = report["results"]
    if report["schema_version"] != reporting.SCHEMA_VERSION or not isinstance(rows, list):
        raise ValueError
    if (not rows or any(row.get("status") in ("FAIL", "NOT_RUN") for row in rows)) and outcome(report) == "PASS":
        raise ValueError
    passed = sum(row["status"] in reporting.PASSED.values() for row in rows)
    stats = [("Checks passed", f"{passed} / {len(rows)}"),
             ("HA target", token(report.get("homeassistant_target"))),
             ("HA version", token(report.get("homeassistant_version"))),
             ("Duration", duration(report.get("duration_seconds")))]
    return "Integration checks", stats, "<h2>Results</h2>" + details(report)


def matrix(report, runs):
    rows = report["targets"]
    if report["schema_version"] != 1 or not isinstance(rows, list) or not rows:
        raise ValueError
    reporting.validate_matrix_reuse(rows)
    data, sections = [], []
    for row in rows:
        target = row["target"]
        reuse = row.get("reused_from")
        source = token(reuse) if reuse else "—"
        data.append((token(target), token(row.get("tag")), token(row.get("homeassistant_version")),
                     badge(outcome(row)), source))
        if reuse:
            continue
        if target in runs:
            run = runs[target]
            sections.append(f'<h2>{token(target)} · {duration(run["duration_seconds"])}</h2>' + details(run))
        elif row["status"] == "ERROR":
            hint = ("Check GitHub release availability or select an explicit tag." if not row.get("tag")
                    else "Check Docker, registry access and the image tag." if not row.get("digest")
                    else "Check the target output directory and runner logs.")
            sections.append(f'<p class="hint">{token(target)} · {hint}</p>')
    if max(row["exit_code"] for row in rows) != report["exit_code"]:
        raise ValueError
    stats = [("Targets", str(len(rows))), ("Passed", str(sum(r["status"] == "PASS" for r in rows))),
             ("Failed or errored", str(sum(r["status"] != "PASS" for r in rows))),
             ("Reused results", str(sum(bool(r.get("reused_from")) for r in rows)))]
    body = "<h2>Home Assistant versions</h2>" + table(
        ("Target", "Image tag", "HA version", "Result", "Reused from"), data)
    return "Compatibility matrix", stats, body + "".join(sections)


def render(report, runs=None):
    status = outcome(report)
    runs = runs or {}
    title, stats, body = matrix(report, runs) if "targets" in report else single(report)
    meta = next(iter(runs.values()), report)
    stamp = meta.get("started_at")
    info = []
    if stamp:
        start = datetime.fromisoformat(stamp)
        if start.tzinfo is None:
            raise ValueError
        info.append(start.astimezone(timezone.utc).strftime("%d %b %Y · %H:%M UTC"))
    if meta.get("runner_version"):
        info.append("Runner " + token(meta["runner_version"]))
    cells = "".join(f'<div class="stat"><small>{label}</small><strong>{value}</strong></div>'
                    for label, value in stats)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · {status} · ha-smoketest</title><style>{CSS}</style></head>
<body><main><header><div class="brand">
<svg aria-hidden="true" viewBox="0 0 32 32" width="30" height="30" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linejoin="round">
<path d="M4 16V12L16 3 28 12V26H4V22 M1 18H10L14 11 18 22 21 16H31"/></svg>
ha-smoketest</div><small>{" · ".join(info)}</small></header>
<div class="title"><h1>{title}</h1>{badge(status)}</div>
<div class="stats">{cells}</div>{body}
<footer>Standalone report · Entity values, account details and raw logs are omitted.</footer>
</main></body></html>
"""


def write(report, folder, runs=None):
    content = render(report, runs)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "report.html"
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    print(f"HTML report → {path}")


def main(argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest report", description=__doc__)
    parser.add_argument("source", type=Path, help="summary.json or matrix.json from a previous run")
    parser.add_argument("--results-dir", type=Path, help="write report.html here (default beside input)")
    args = parser.parse_args(argv)
    try:
        folder = args.results_dir or args.source.parent
        if not args.source.is_file() or args.source.stat().st_size > 8 * 1024 * 1024:
            raise ValueError
        if (folder / "report.html").resolve() == args.source.resolve():
            raise ValueError
        write(json.loads(args.source.read_bytes()), folder)
    except ERRORS:
        print("Cannot render report. Check JSON format, input size and output permissions.", file=sys.stderr)
        return 2
    return 0
