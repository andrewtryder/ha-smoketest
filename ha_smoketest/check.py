"""Test one HACS checkout or public release without a config file or login."""

import argparse
import os
from pathlib import Path
import signal
import sys
import tempfile

from . import cli, config, discovery, matrix


def check(args, snapshot):
    versions = args.ha or (matrix.DEFAULTS if args.matrix else ["stable"])
    reserved = {"matrix.json", "report.html"} if args.html else {"matrix.json"}
    if args.matrix and any(tag.casefold() in reserved for tag in versions):
        raise config.Invalid("image tag conflicts with a matrix output file")
    if args.matrix and (args.baseline or args.clean_on_success):
        raise config.Invalid("matrix checks require separate reports without baseline or clean-on-success")
    if args.baseline and len(versions) != 1:
        raise config.Invalid("use a separate baseline and invocation for each HA target")
    if not all(config.matches(config.TAG, tag) for tag in versions):
        raise config.Invalid("invalid Home Assistant image tag")
    if len({v.casefold() for v in versions}) != len(versions):
        raise config.Invalid("supply each Home Assistant version once")
    if args.domain is not None and not config.matches(config.NAME, args.domain):
        raise config.Invalid("invalid domain")
    components = snapshot / "custom_components"
    components.mkdir()
    if args.github:
        repo, domain, release = discovery.release(args.github, components, args.domain)
    else:
        domain = discovery.checkout(args.path or Path.cwd(), components, args.domain)
        repo, release = "local/" + domain, "local"

    spec = {"domain": domain, "setup": "platform", "local_path": str(snapshot),
            "modules": args.module or []}
    if args.import_only:
        spec = {"domain": domain, "setup": "install_only", "local_path": str(snapshot),
                "install_requirements": True}
    plan = config.validate({"version": 1, "integrations": {repo: spec}}, Path.cwd())
    spec["_source_release"] = release
    print(f"Selected {repo} ({release}), domain {domain}, check {spec['setup']}")
    if args.dry_run:
        print("Source validated. No imports run. Home Assistant targets: " + ", ".join(versions))
        return 0

    # Use a single immutable source snapshot, even if 'latest' moves during a run.
    if args.matrix:
        return matrix.run(args, plan, versions)
    codes = {}
    for tag in versions:
        folder = args.results_dir / tag if len(versions) > 1 else args.results_dir
        plan["homeassistant"]["version"] = tag
        plan["runner"]["results_dir"] = str(folder)
        print(f"Home Assistant {tag} → {folder}", flush=True)
        codes[tag] = cli.run(plan, Path.cwd(), propagate_interrupt=True,
                             write_junit=args.junit, write_html=args.html,
                             clean_on_success=args.clean_on_success,
                             baseline=args.baseline, fail_on_regression=args.fail_on_regression)
    if len(codes) > 1:
        print("Compatibility  " + "  ".join(
            f"{tag} {('PASS', 'FAIL', 'ERROR')[code]}" for tag, code in codes.items()
        ))
    return max(codes.values())


def main(argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest check", description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("path", type=Path, nargs="?", help="repository root (default current directory)")
    source.add_argument("--github", metavar="OWNER/REPO[@TAG]", help="download a public GitHub release")
    parser.add_argument("--domain", help="select a component in a multi-integration repository")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--module", action="append", help="also require this module, repeatable")
    mode.add_argument("--import-only", action="store_true", help="only import the package and requirements")
    parser.add_argument("--matrix", action="store_true",
                        help="compare unique HA images (stable, beta, previous or repeated --ha tags)")
    parser.add_argument("--ha", action="append", metavar="TAG",
                        help="HA image tag (default stable), repeat to compare versions")
    parser.add_argument("--dry-run", action="store_true", help="check the source layout without Docker")
    default = "/results" if os.environ.get("HA_SMOKETEST_CONTAINER") == "1" else "smoketest-results"
    parser.add_argument("--results-dir", type=Path, default=Path(default))
    cli.report_options(parser)
    args = parser.parse_args(argv)
    if args.fail_on_regression and not args.baseline:
        parser.error("--fail-on-regression requires --baseline")
    if args.dry_run and (args.html or args.junit or args.clean_on_success or args.baseline):
        parser.error("--dry-run does not create reports")
    previous = signal.signal(signal.SIGTERM, cli.interrupt)
    try:
        with tempfile.TemporaryDirectory(prefix="ha-source-") as directory:
            return check(args, Path(directory))
    except config.Invalid as exc:
        print(f"Cannot check integration: {exc}", file=sys.stderr)
    except OSError:
        print("Cannot stage integration. Check temporary directory access.", file=sys.stderr)
    except KeyboardInterrupt:
        print("Check interrupted", file=sys.stderr)
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 2
