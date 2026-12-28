"""Command line and reporting. Never print raw API responses or Docker output."""

from __future__ import annotations

import signal
import sys
import tempfile
import time
import argparse
from pathlib import Path
from urllib.error import HTTPError

from . import html_report, junit, regression, reporting, runtime
from .config import TAG, Invalid, Missing, environment, load, matches, variables
from .homeassistant import Failure, HomeAssistant


def _apply_failure(row, exc: Failure) -> None:
    row["status"] = "FAIL"
    row["failure_category"] = exc.category
    row["reason"] = exc.reason
    details = dict(exc.details)
    if "config_entry_state" in details:
        row["config_entry_state"] = details.pop("config_entry_state")
    if "setup_duration_seconds" in details:
        row["setup_duration_seconds"] = details.pop("setup_duration_seconds")
    if "required_entities" in details:
        row["required_entities"] = details.pop("required_entities")
    for key in ("entity_diagnostics", "expected_unknown"):
        if value := details.pop(key, None):
            row[key] = value
    if "entities_total" in details:
        row["entities"] = {
            "total": details.pop("entities_total"),
            "healthy": details.pop("entities_healthy"),
            "unknown": details.pop("entities_unknown"),
            "unavailable": details.pop("entities_unavailable"),
        }
    row["diagnostics"] = {
        "title": exc.title,
        **details,
    }


def check_entry(ha, name, spec, row, timeout):
    start = time.monotonic()
    try:
        if spec["setup"] in ("install_only", "platform"):
            modules = runtime.import_component(
                name, spec["domain"], install_requirements=spec.get("install_requirements", False),
                modules=spec.get("modules"), timeout=timeout,
            )
            if spec["setup"] == "platform":
                row["diagnostics"]["modules"] = modules
                row["status"] = "PLATFORM_OK"
            else:
                row["status"] = "IMPORTED"
            row["reason"] = "setup not tested"
            return
        result = ha.check(spec, timeout)
        row["status"] = "PASS"
        row["reason"] = ""
        row["failure_category"] = None
        row["config_entry_state"] = result.config_entry_state
        row["setup_duration_seconds"] = result.setup_duration_seconds
        row["entities"] = {
            "total": result.entities_total,
            "healthy": result.entities_healthy,
            "unknown": result.entities_unknown,
            "unavailable": result.entities_unavailable,
        }
        row["required_entities"] = result.required_entities
        if result.entity_diagnostics:
            row["entity_diagnostics"] = result.entity_diagnostics
        if result.expected_unknown:
            row["expected_unknown"] = result.expected_unknown
        if result.entity_health is not None:
            row["entity_health"] = result.entity_health
        row["diagnostics"] = {"entities_checked": True}
    except Missing as exc:
        row["status"] = "SKIPPED"
        row["failure_category"] = None
        row["reason"] = f"missing environment variable {exc}"
    except Failure as exc:
        _apply_failure(row, exc)
    except Invalid as exc:
        _apply_failure(
            row,
            Failure("config_flow_failure", "Invalid configuration", str(exc)),
        )
    except TimeoutError:
        _apply_failure(
            row,
            Failure(
                "config_entry_setup_timeout",
                "Config entry setup timeout",
                f"Setup timed out after {timeout} seconds",
                {"timeout_seconds": timeout},
            ),
        )
    except HTTPError as exc:
        _apply_failure(
            row,
            Failure(
                "api_error",
                "Home Assistant API error",
                f"Home Assistant HTTP {exc.code}",
                {"http_status": exc.code},
            ),
        )
    except Exception:
        _apply_failure(
            row,
            Failure(
                "api_error",
                "Home Assistant API error",
                "import or Home Assistant API error",
            ),
        )
    finally:
        row["duration_seconds"] = round(time.monotonic() - start, 3)


def execute(cfg, root, report):
    components = root / "custom_components"
    components.mkdir()
    ready = []
    for repo, spec in cfg["integrations"].items():
        level = spec.get("setup", "flow")
        row = reporting.new_result_row(repo, spec["domain"], "import" if level == "install_only" else level)
        report["results"].append(row)
        stage_start = time.monotonic()
        try:
            row["release"] = runtime.install(repo, spec, components)
        except Failure as exc:
            _apply_failure(row, exc)
            row["duration_seconds"] = round(time.monotonic() - stage_start, 3)
        except HTTPError as exc:
            _apply_failure(
                row,
                Failure(
                    "download_failure",
                    "Integration download failed",
                    f"release HTTP {exc.code}",
                    {"http_status": exc.code},
                ),
            )
            row["duration_seconds"] = round(time.monotonic() - stage_start, 3)
        except Exception:
            reason = (
                "invalid local component"
                if "local_path" in spec
                else "download or invalid release"
            )
            _apply_failure(
                row,
                Failure("download_failure", "Integration download failed", reason),
            )
            row["duration_seconds"] = round(time.monotonic() - stage_start, 3)
        else:
            ready.append((spec, row))
    if not ready:
        return
    report["phase"] = "Docker startup"
    with runtime.container(root, cfg["homeassistant"]) as (name, url):
        report["phase"] = "Home Assistant onboarding"
        ha = HomeAssistant(url)
        version = ha.onboard(cfg["homeassistant"]["startup_timeout_seconds"])
        previous = report["homeassistant_version"]
        report["homeassistant_version"] = version if previous in (None, version) else "mixed"
        report["phase"] = "integration checks"
        for spec, row in ready:
            check_entry(ha, name, spec, row, cfg["runner"]["timeout_seconds"])
        report["phase"] = "log scan"
        errors = runtime.scan_log_errors(name, [row["domain"] for _, row in ready])
        for _, row in ready:
            info = errors.get(row["domain"])
            if not info:
                continue
            row.setdefault("diagnostics", {})["log_error_count"] = info["count"]
            row["diagnostics"]["log_error_loggers"] = info["loggers"]
            if row["status"] != "FAIL":
                row["status"] = "FAIL"
                row["failure_category"] = "log_error"
                row["reason"] = "integration logged an error"
                row["diagnostics"]["title"] = "Integration logged errors"
        report["phase"] = "Docker teardown"


def save(report, folder):
    """Atomically write summary.json inside folder."""
    return reporting.save_summary(report, folder)


def run(cfg, base, *, prometheus_file=None, env_override=None, partial=False,
        isolate=False, propagate_interrupt=False, write_junit=False, write_html=False, clean_on_success=False,
        baseline=None, fail_on_regression=False, track_entities=False, on_report=None):
    target = cfg["homeassistant"]["version"]
    results_dir = base / cfg["runner"]["results_dir"]
    prom_path = prometheus_file or cfg["runner"].get("prometheus_file")
    previous = None
    if write_html and prom_path and Path(prom_path).resolve() == (results_dir / "report.html").resolve():
        print("Choose a different Prometheus path from report.html.", file=sys.stderr)
        return 2
    if baseline is not None:
        try:
            outputs = [results_dir / "summary.json", results_dir / "junit.xml"]
            if write_html:
                outputs.append(results_dir / "report.html")
            if prom_path:
                outputs.append(Path(prom_path))
            if partial or any(baseline.resolve() == p.resolve() for p in outputs):
                raise ValueError
            previous = regression.load(baseline, target)
            for repo, spec in cfg["integrations"].items():
                item = previous[1].get(spec["domain"])
                if item and item["repo"] != repo:
                    raise ValueError
        except regression.ERRORS:
            print("Invalid baseline. Check path, full selection, repository and HA target.", file=sys.stderr)
            return 2
    if track_entities or (previous and any("entity_health" in r for r in previous[1].values())):
        cfg = {**cfg, "integrations": {repo: dict(spec, _track_entities=True)
                                      for repo, spec in cfg["integrations"].items()}}
    started_at = reporting.utc_now()
    start_mono = time.monotonic()
    env_label = reporting.detect_environment(
        env_override or cfg["runner"].get("environment")
    )
    report = reporting.new_report(started_at, env_label)
    report["homeassistant_target"] = target
    report["selection"] = "partial" if partial else "full"
    interrupted = False
    try:
        groups = [{repo: spec} for repo, spec in cfg["integrations"].items()] if isolate else [cfg["integrations"]]
        for group in groups:
            report["phase"] = "integration staging"
            with tempfile.TemporaryDirectory(prefix="ha-smoketest-") as directory:
                execute({**cfg, "integrations": group}, Path(directory), report)
        report["phase"] = "complete"
    except Failure as exc:
        report["infrastructure_error"] = {
            "category": exc.category,
            "reason": exc.reason,
        }
        print(
            f"Infrastructure error during {report['phase']}: {exc.reason}",
            file=sys.stderr,
        )
        code = 2
    except (Exception, KeyboardInterrupt) as exc:
        interrupted = isinstance(exc, KeyboardInterrupt)
        report["infrastructure_error"] = {
            "category": "infrastructure_error",
            "reason": f"Infrastructure error during {report['phase']}",
        }
        print(f"Infrastructure error during {report['phase']}", file=sys.stderr)
        code = 2
    else:
        failures = {"FAIL", "NOT_RUN"}
        if cfg["runner"]["fail_on_skipped"]:
            failures.add("SKIPPED")
        code = int(any(row["status"] in failures for row in report["results"]))

    finished_at = reporting.utc_now()
    report["finished_at"] = reporting.iso_utc(finished_at)
    report["duration_seconds"] = round(time.monotonic() - start_mono, 3)
    report["exit_code"] = code
    report["status"] = "PASS" if code == 0 else ("FAIL" if code == 1 else "ERROR")

    if interrupted and propagate_interrupt:
        raise KeyboardInterrupt
    if report["infrastructure_error"]:
        print("Try: " + reporting.phase_hint(report["phase"]), file=sys.stderr)
    report["coverage"] = reporting.coverage(report["results"])
    for row in report["results"]:
        if row["status"] == "FAIL":
            row["diagnostics"]["hint"] = reporting.hint(row)
        print(reporting.format_result_block(row))
    print("Coverage (passed/selected) " + ", ".join(
        f"{level} {counts['passed']}/{counts['selected']}"
        for level, counts in report["coverage"].items()
    ))

    if previous and code != 2:
        try:
            changes = regression.compare(previous, report)
        except regression.ERRORS:
            print("Cannot compare this report to baseline.", file=sys.stderr)
            report.update(exit_code=2, status="ERROR", infrastructure_error={
                "category": "baseline_error", "reason": "Incompatible regression data"})
            code = 2
        else:
            regression.display(changes)
            report["regressions"] = changes
            if changes and fail_on_regression:
                report.update(exit_code=1, status="FAIL", regression_failed=True)
                code = 1
    # Never unlink an earlier run's artifacts or clean a caller-owned directory.
    clean = clean_on_success and code == 0 and not report.get("regressions") and all(
        row["status"] in reporting.PASSED.values() for row in report["results"]
    )
    output_error = False
    if write_html:
        try:
            html_report.write(report, results_dir)
        except html_report.ERRORS:
            print("Unable to write report.html. Check results directory permissions.", file=sys.stderr)
            output_error = True
    if write_junit:
        try:
            junit.write(report, cfg["homeassistant"]["version"], results_dir)
        except OSError:
            print("Unable to write junit.xml. Check results directory permissions.", file=sys.stderr)
            output_error = True
    if prom_path is not None:
        try:
            reporting.write_prometheus(report, Path(prom_path))
        except OSError:
            print("Unable to write Prometheus metrics", file=sys.stderr)
            output_error = True
    if not clean or output_error:
        try:
            save(report, results_dir)
        except OSError:
            print("Unable to write summary. Check results directory permissions.", file=sys.stderr)
            return 2
    else:
        print("All checks passed. No new summary.json written.")
    if on_report is not None:
        on_report(report)
    return 2 if output_error else code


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
            status += (
                " (conditional unset: " + ", ".join(sorted(conditional - present)) + ")"
            )
        flag = "" if spec.get("enabled", True) else " [disabled]"
        print(f"{repo}{flag}: {status}")
    return code


def report_options(parser):
    parser.add_argument("--baseline", type=Path, help="compare against a trusted baseline for this HA target")
    parser.add_argument("--fail-on-regression", action="store_true", help="exit 1 on regression signals")
    parser.add_argument("--html", action="store_true", help="write a standalone report.html")
    parser.add_argument("--junit", action="store_true", help="write junit.xml in each results directory")
    parser.add_argument("--clean-on-success", action="store_true",
                        help="omit new summary.json when every check passes, retaining explicit exports")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("baseline", "compare"):
        return regression.main(argv[0], argv[1:])
    if argv and argv[0] == "discover":
        from . import onboarding
        return onboarding.main(argv[1:])
    if argv and argv[0] == "report":
        return html_report.main(argv[1:])
    if argv and argv[0] == "doctor":
        from . import doctor
        return doctor.main(argv[1:])
    if argv and argv[0] == "check":
        from . import check
        return check.main(argv[1:])
    if argv and argv[0] == "init":
        from . import project
        return project.main(argv[1:])
    if argv and argv[0] == "export":
        from . import export
        return export.main(argv[1:])
    parser = argparse.ArgumentParser(
        prog="ha-smoketest", description="Test custom integrations in disposable Home Assistant containers.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Start in a trusted integration checkout
  ha-smoketest doctor --checkout .
  ha-smoketest check --dry-run
  ha-smoketest check --html
  ha-smoketest check --matrix --html

Render an existing result without Docker
  ha-smoketest report smoketest-results/summary.json""",
    )
    parser.add_argument("command", choices=("baseline", "compare", "report", "discover", "doctor", "check", "init", "validate", "check-env", "run", "export"),
                        help="Start with check in an integration checkout or init for GitHub Actions or a monitoring project")
    report_options(parser)
    parser.add_argument("--track-entities", action="store_true",
                        help="include pseudonymous entity health for exact comparisons")
    parser.add_argument("--isolate", action="store_true", help="run each integration in its own HA container")
    parser.add_argument("--ha", metavar="TAG", help="run only: override the configured HA version")
    parser.add_argument("--results-dir", type=Path, help="override results_dir for this run")
    parser.add_argument("--config", type=Path, default=Path("smoketest.yaml"))
    parser.add_argument("--only", metavar="OWNER/REPO")
    parser.add_argument(
        "--env-root",
        metavar="DIR",
        help="look up DIR/<repository>/.env for configured integrations",
    )
    parser.add_argument(
        "--include-disabled",
        action="store_true",
        help="check-env only: inspect disabled entries without running them",
    )
    parser.add_argument(
        "--prometheus-file",
        type=Path,
        metavar="PATH",
        help="run only: write optional Prometheus textfile metrics atomically",
    )
    parser.add_argument(
        "--environment",
        metavar="NAME",
        help="run only: override execution environment label (local, circleci, github_actions)",
    )
    args = parser.parse_args(argv)
    if args.fail_on_regression and not args.baseline:
        parser.error("--fail-on-regression requires --baseline")
    if (args.track_entities or args.baseline) and args.command != "run":
        parser.error("--track-entities and --baseline require run")
    if args.command in ("baseline", "compare", "report", "discover", "doctor", "check", "init", "export"):
        parser.error(f"put {args.command} first, followed by its options")
    if (args.html or args.junit or args.clean_on_success) and args.command != "run":
        parser.error("--html, --junit and --clean-on-success are only for run or check")
    if (args.isolate or args.ha is not None) and args.command != "run":
        parser.error("--isolate and --ha are only for run")
    if args.ha is not None and not matches(TAG, args.ha):
        parser.error("invalid Home Assistant image tag")
    if args.results_dir is not None and args.command != "run":
        parser.error("--results-dir is only for run")
    if args.include_disabled and args.command != "check-env":
        parser.error("--include-disabled is only for check-env")
    if (args.prometheus_file or args.environment) and args.command != "run":
        parser.error("--prometheus-file and --environment are only for run")
    if args.environment and not __import__("re").fullmatch(
        r"[a-z0-9_-]{1,32}", args.environment
    ):
        parser.error("--environment must match [a-z0-9_-]{1,32}")
    try:
        cfg = load(
            args.config,
            args.only,
            include_disabled=args.include_disabled,
            env_root=args.env_root,
        )
        if args.command == "check-env":
            return check_env(cfg)
    except Invalid as exc:
        print(f"Invalid config: {exc}", file=sys.stderr)
        return 2
    if args.command == "validate":
        print(f"Valid configuration ({len(cfg['integrations'])} enabled)")
        return 0
    if args.ha is not None:
        cfg["homeassistant"]["version"] = args.ha
    if args.results_dir is not None:
        cfg["runner"]["results_dir"] = str(args.results_dir.resolve())
    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        return run(
            cfg,
            args.config.resolve().parent,
            prometheus_file=args.prometheus_file,
            env_override=args.environment,
            partial=bool(args.only),
            isolate=args.isolate,
            write_junit=args.junit,
            write_html=args.html,
            clean_on_success=args.clean_on_success,
            baseline=args.baseline, fail_on_regression=args.fail_on_regression,
            track_entities=args.track_entities,
        )
    finally:
        signal.signal(signal.SIGTERM, previous)
