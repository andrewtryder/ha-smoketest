"""Check local prerequisites without pulling images, staging code or logging in."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from . import config, discovery, runtime
from .onboarding import valid_component


def writable(directory):
    # Probe the closest existing parent without creating the result directory.
    while not directory.exists():
        if directory.is_symlink() or directory == directory.parent:
            return False
        directory = directory.parent
    try:
        with tempfile.TemporaryFile(dir=directory):
            return True
    except OSError:
        return False


def main(argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest doctor", description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--checkout", type=Path, metavar="PATH",
                        help="check a local integration without reading config or dotenv files")
    parser.add_argument("--domain", help="select one component with --checkout")
    parser.add_argument("--results-dir", type=Path, help="check an output location with --checkout")
    source.add_argument("--config", type=Path, help="default smoketest.yaml when present")
    parser.add_argument("--only", metavar="OWNER/REPO")
    parser.add_argument("--env-root", metavar="DIR")
    args = parser.parse_args(argv)
    if args.checkout and (args.only or args.env_root):
        parser.error("--only and --env-root require configuration mode")
    if (args.domain or args.results_dir) and not args.checkout:
        parser.error("--domain and --results-dir require --checkout")
    code = 0

    def check(ok, label, hint, severity=2):
        nonlocal code
        if ok:
            print("OK   " + label)
        else:
            print("FAIL " + label + " — " + hint)
            code = max(code, severity)

    try:
        runtime.docker("info", "--format", "{{.ServerVersion}}", timeout=10)
    except FileNotFoundError:
        check(False, "Docker CLI", "Install Docker and check PATH.")
    except (OSError, subprocess.SubprocessError):
        check(False, "Docker engine", "Start Docker and check the active context and socket permissions.")
    else:
        check(True, "Docker engine", "")
    try:
        with tempfile.TemporaryDirectory() as root:
            check(writable(Path(root)), "Temporary storage", "Check TMPDIR and permissions.")
    except OSError:
        check(False, "Temporary storage", "Check TMPDIR and permissions.")

    if args.checkout:
        try:
            domain = discovery.checkout_domain(args.checkout, args.domain)
            source = args.checkout / "custom_components" / domain
            if valid_component(source, domain):
                check(True, domain + " manifest and package", "")
                manifest = json.loads((source / "manifest.json").read_bytes())
                requirements = manifest.get("requirements", [])
                valid = isinstance(requirements, list) and all(
                    isinstance(item, str) and item.strip() for item in requirements)
                check(valid, "Requirement declarations", "Use a list of nonempty strings in manifest.json.")
            else:
                check(False, "Integration layout",
                      "Check manifest.json syntax and domain, __init__.py and symlinks.")
        except config.Invalid as exc:
            check(False, "Integration layout", str(exc))
        except (OSError, ValueError, RecursionError):
            check(False, "Integration layout", "Check file permissions and manifest.json.")
        default = "/results" if os.environ.get("HA_SMOKETEST_CONTAINER") == "1" else "smoketest-results"
        results = args.results_dir or Path(default)
        check(writable(results) and not any((results / name).is_dir() for name in
              ("summary.json", "report.html", "junit.xml", "matrix.json")),
              "Results directory", "Choose a writable --results-dir without conflicting directories.")
        if code == 0:
            print("Next, run ha-smoketest check --dry-run with the same checkout and domain.")
        return code

    path = args.config or Path("smoketest.yaml")
    if not (args.config or args.only or args.env_root or path.exists() or path.is_symlink()):
        print("SKIP No smoketest.yaml. Use doctor --checkout . for an integration or --config FILE for a plan.")
        return code
    try:
        cfg = config.load(path, args.only, env_root=args.env_root)
        check(True, "Configuration", "")
        results = path.resolve().parent / cfg["runner"]["results_dir"]
        summary = results / "summary.json"
        check(writable(results) and not summary.is_dir(), "Results directory",
              "Check runner.results_dir and write permissions.")
        for repo, spec in cfg["integrations"].items():
            if "local_path" in spec:
                source = spec["local_path"] / "custom_components" / spec["domain"]
                ok = not source.parent.is_symlink() and not source.is_symlink()
                check(ok and valid_component(source, spec["domain"]), repo + " local source",
                      "Check local_path, manifest domain, __init__.py and symlinks.")
            required, conditional = config.variables(spec)
            if required or conditional:
                values = config.environment(spec)
                missing = sorted(name for name in required if not values.get(name))
                check(not missing, repo + " inputs",
                      "Missing " + ", ".join(missing) + ". Check env_file or --env-root.", 1)
                for name in sorted(conditional):
                    if not values.get(name):
                        print(f"INFO {repo} conditional input unset: {name}")
    except (config.Invalid, OSError, ValueError, RuntimeError) as exc:
        check(False, "Configuration", str(exc) if isinstance(exc, config.Invalid) else "Check paths and permissions.")
    return code
