"""Command line and reporting. Never print raw API responses or Docker output."""

import argparse
import json
import os
import signal
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError

from . import runtime
from .config import Invalid, Missing, environment, load, variables
from .homeassistant import Failure, HomeAssistant


def check_entry(ha, name, spec, row, timeout):
    try:
        if spec["setup"] == "install_only":
            runtime.import_component(name, spec["domain"])
            row.update(status="IMPORTED", reason="setup not tested")
            return
        good, total = ha.check(spec, timeout)
        row.update(status="PASS", healthy=good, total=total, reason="")
    except Missing as exc:
        row.update(status="SKIPPED", reason=f"missing environment variable {exc}")
    except (Invalid, Failure) as exc:
        row.update(status="FAIL", reason=str(exc))
    except TimeoutError:
        row.update(status="FAIL", reason="setup or entity timeout")
    except HTTPError as exc:
        row.update(status="FAIL", reason=f"Home Assistant HTTP {exc.code}")
    except Exception:
        row.update(status="FAIL", reason="import or Home Assistant API error")


def execute(cfg, root, report):
    components = root / "custom_components"
    components.mkdir()
    ready = []
    for repo, spec in cfg["integrations"].items():
        row = {"repo": repo, "domain": spec["domain"], "status": "NOT_RUN", "reason": ""}
        report["results"].append(row)
        try:
            row["release"] = runtime.install(repo, spec, components)
        except HTTPError as exc:
            row.update(status="FAIL", reason=f"release HTTP {exc.code}")
        except Exception:
            reason = "invalid local component" if "local_path" in spec else "download or invalid release"
            row.update(status="FAIL", reason=reason)
        else:
            ready.append((spec, row))
    if not ready:
        return
    report["phase"] = "Docker startup"
    with runtime.container(root, cfg["homeassistant"]) as (name, url):
        report["phase"] = "Home Assistant onboarding"
        ha = HomeAssistant(url)
        report["homeassistant"] = ha.onboard(cfg["homeassistant"]["startup_timeout_seconds"])
        report["phase"] = "integration checks"
        for spec, row in ready:
            check_entry(ha, name, spec, row, cfg["runner"]["timeout_seconds"])
        report["phase"] = "log scan"
        errors = runtime.log_errors(name, [row["domain"] for _, row in ready])
        for _, row in ready:
            if row["domain"] in errors and row["status"] != "FAIL":
                row.update(status="FAIL", reason="integration logged an error")
        report["phase"] = "Docker teardown"


def save(report, folder):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    os.replace(out.name, folder / "summary.json")


def run(cfg, base):
    report = {"results": [], "phase": "preparation"}
    try:
        with tempfile.TemporaryDirectory(prefix="ha-smoketest-") as directory:
            execute(cfg, Path(directory), report)
        report["phase"] = "complete"
    except (Exception, KeyboardInterrupt):
        print(f"Infrastructure error during {report['phase']}", file=sys.stderr)
        code = 2
    else:
        failures = {"FAIL", "NOT_RUN"}
        if cfg["runner"]["fail_on_skipped"]:
            failures.add("SKIPPED")
        code = int(any(row["status"] in failures for row in report["results"]))
    report["exit_code"] = code
    print(f"{'DOMAIN':26} {'RELEASE':16} {'STATUS':10} DETAILS")
    for row in report["results"]:
        detail = row["reason"] or f"{row.get('healthy', 0)}/{row.get('total', 0)} entities"
        print(f"{row['domain']:26} {row.get('release', '-'):16} {row['status']:10} {detail}")
    try:
        save(report, base / cfg["runner"]["results_dir"])
    except OSError:
        print("Unable to write summary", file=sys.stderr)
        return 2
    return code


def interrupt(signum, frame):
    raise KeyboardInterrupt


def check_env(cfg):
    """Offline preflight. Print names only, even when some fields are unset."""
    code = 0
    for repo, spec in cfg["integrations"].items():
        required, conditional = variables(spec)
        values = environment(spec)
        present = {key for key, value in values.items() if value}
        missing = required - present
        status = "MISSING " + ", ".join(sorted(missing)) if missing else "OK"
        if not required and not conditional:
            status = "no variables"
        if missing:
            code = 1
        if conditional - present:
            status += " (conditional unset: " + ", ".join(sorted(conditional - present)) + ")"
        flag = "" if spec.get("enabled", True) else " [disabled]"
        print(f"{repo}{flag}: {status}")
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ha-smoketest", description=__doc__)
    parser.add_argument("command", choices=("validate", "check-env", "run"))
    parser.add_argument("--config", type=Path, default=Path("smoketest.yaml"))
    parser.add_argument("--only", metavar="OWNER/REPO")
    parser.add_argument("--env-root", metavar="DIR",
                        help="look up DIR/<repository>/.env for configured integrations")
    parser.add_argument("--include-disabled", action="store_true",
                        help="check-env only: inspect disabled entries without running them")
    args = parser.parse_args(argv)
    if args.include_disabled and args.command != "check-env":
        parser.error("--include-disabled is only for check-env")
    try:
        cfg = load(args.config, args.only, include_disabled=args.include_disabled,
                   env_root=args.env_root)
        if args.command == "check-env":
            return check_env(cfg)
    except Invalid as exc:
        print(f"Invalid config: {exc}", file=sys.stderr)
        return 2
    if args.command == "validate":
        print(f"Valid configuration ({len(cfg['integrations'])} enabled)")
        return 0
    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        return run(cfg, args.config.resolve().parent)
    finally:
        signal.signal(signal.SIGTERM, previous)
