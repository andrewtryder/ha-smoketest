"""Check local prerequisites without pulling images, staging code or logging in."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

from . import config, runtime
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
    parser.add_argument("--config", type=Path, help="default smoketest.yaml when present")
    parser.add_argument("--only", metavar="OWNER/REPO")
    parser.add_argument("--env-root", metavar="DIR")
    args = parser.parse_args(argv)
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

    path = args.config or Path("smoketest.yaml")
    if not (args.config or args.only or args.env_root or path.exists() or path.is_symlink()):
        print("SKIP No smoketest.yaml. Run discover --interactive or pass --config FILE.")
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
