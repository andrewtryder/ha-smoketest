"""Resolve and compare official Home Assistant images for a single check."""

import json
from pathlib import Path
import re
import subprocess
import sys

from . import cli, html_report, reporting, runtime

DEFAULTS = ["stable", "beta", "previous"]
STATUS = ("PASS", "FAIL", "ERROR")


def previous_release():
    """Newest patch in the preceding stable calendar month, including January rollover."""
    releases = json.loads(runtime.download(
        "https://api.github.com/repos/home-assistant/core/releases?per_page=100",
        8 * 1024 * 1024,
    ))
    if not isinstance(releases, list):
        raise ValueError
    versions = []
    for release in releases:
        if (not isinstance(release, dict) or release.get("draft") is not False
                or release.get("prerelease") is not False):
            continue
        tag = release.get("tag_name")
        if isinstance(tag, str) and re.fullmatch(r"[0-9]{4}\.(?:[1-9]|1[0-2])\.[0-9]{1,4}", tag):
            versions.append(tuple(map(int, tag.split("."))))
    year, month, _ = max(versions)
    previous = (year, month - 1) if month > 1 else (year - 1, 12)
    return ".".join(map(str, max(v for v in versions if v[:2] == previous)))


def pull(tag):
    # Use the registry digest printed for this pull. RepoDigests[0] can belong
    # to a different repository or an earlier pull of the same local image.
    output = runtime.docker("pull", runtime.HA_IMAGE + ":" + tag, timeout=900)
    match = re.search(r"^Digest:\s*(sha256:[0-9a-f]{64})\s*$", output, re.MULTILINE)
    if not match:
        raise ValueError
    return match[1]


def run(args, plan, targets):
    rows = []
    seen = {}
    runs = {}
    for target in targets:
        row = dict(target=target, tag=None, digest=None, reused_from=None,
                   homeassistant_version=None, status="ERROR", exit_code=2)
        rows.append(row)
        try:
            row["tag"] = previous_release() if target == "previous" else target
            digest = row["digest"] = pull(row["tag"])
        except (ValueError, OSError, subprocess.SubprocessError):
            phase = "resolve previous release" if row["tag"] is None else "resolve image digest"
            print(f"Cannot {phase} for {target}. Check GitHub, Docker and tag availability.",
                  file=sys.stderr)
            continue
        if digest in seen:
            original = seen[digest]
            row.update(reused_from=original["target"], status=original["status"],
                       exit_code=original["exit_code"],
                       homeassistant_version=original["homeassistant_version"])
            continue

        folder = args.results_dir / target
        print(f"Home Assistant {target} ({row['tag']}) → {folder}", flush=True)
        settings = dict(plan["homeassistant"], version=target, _digest=digest)
        runner = dict(plan["runner"], results_dir=str(folder))

        def collect(report):
            row["homeassistant_version"] = reporting.safe_code(report["homeassistant_version"])
            if args.html:
                runs[target] = report

        code = cli.run(dict(plan, homeassistant=settings, runner=runner), Path.cwd(),
                       propagate_interrupt=True, write_junit=args.junit,
                       on_report=collect)
        row.update(status=STATUS[code], exit_code=code)
        seen[digest] = row

    code = max(row["exit_code"] for row in rows)
    report = dict(schema_version=1, status=STATUS[code], exit_code=code, targets=rows)
    print(render(report))
    try:
        reporting.save_summary(report, args.results_dir, filename="matrix.json")
    except OSError:
        print("Cannot write matrix.json. Check results directory permissions.", file=sys.stderr)
        return 2
    if args.html:
        try:
            html_report.write(report, args.results_dir, runs)
        except html_report.ERRORS:
            print("Cannot write report.html. Check results directory permissions.", file=sys.stderr)
            return 2
    return code


def render(report):
    reporting.validate_matrix_reuse(report["targets"])
    lines = ["## Home Assistant compatibility", "",
             "| Target | Image tag | HA version | Result | Reused from |",
             "| --- | --- | --- | --- | --- |"]
    for row in report["targets"]:
        cells = [reporting.safe_code(row[key]) or "—" for key in
                 ("target", "tag", "homeassistant_version", "status", "reused_from")]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
