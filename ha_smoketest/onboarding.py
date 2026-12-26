"""Discover local components and build a private configuration without running code."""

import argparse
import os
from pathlib import Path
import re
import sys

import yaml

from . import config, runtime


def valid_component(source, domain):
    try:
        for path in (source / "manifest.json", source / "__init__.py"):
            if path.is_symlink() or not path.is_file():
                return False
        runtime.validate_component(source, domain)
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        return False
    return True


def components(root):
    """Look only at the root and its immediate non-hidden children."""
    if root.is_symlink() or not root.is_dir():
        raise config.Invalid("expected a local directory, not a symlink")
    roots = [root, *sorted(p for p in root.iterdir()
                           if not p.name.startswith(".") and not p.is_symlink() and p.is_dir())]
    for repo in roots:
        source = repo / "custom_components"
        if source.is_symlink() or not source.is_dir():
            continue
        for component in sorted(source.iterdir()):
            domain = component.name
            if not config.matches(config.NAME, domain) or component.is_symlink() or not component.is_dir():
                continue
            manifest = component / "manifest.json"
            if manifest.is_symlink() or not manifest.is_file():
                continue
            if not valid_component(component, domain):
                print(f"Skipped {domain}: check manifest.json and __init__.py", file=sys.stderr)
                continue
            yield repo.resolve(), domain


def configure(domain, path):
    """Only accept placeholder names. Never prompt for, or read, a credential."""
    choice = input(f"{domain} [p]latform, [f]low or [s]kip? [p] ").strip().lower() or "p"
    if choice == "s":
        return None
    if choice == "p":
        return {"setup": "platform"}
    if choice != "f":
        raise config.Invalid("choose p, f or s")
    print("Flow setup can change accounts. Review the generated plan before running it.")
    print("Enter field names only (e.g. username password). Never enter credentials.")
    fields = input("Fields for the user step (space separated): ").split()
    step = {"step": "user"}
    if domain == "voipms":
        step["manage_webhook"] = False
    for field in fields:
        if not config.matches(config.NAME, field) or field in step or field in ("menu", "optional"):
            raise config.Invalid("expected unique user field names")
        suggested = f"{domain}_{field}".upper()
        name = input(f"Variable name for {field} [{suggested}]: ").strip() or suggested
        if not re.fullmatch(r"[A-Z_][A-Z_0-9]*", name):
            raise config.Invalid("enter an uppercase environment variable name only")
        step[field] = "${" + name + "}"
    spec = {"setup": "flow", "flow_steps": [step]}
    if fields:
        spec["env_file"] = os.path.join(path, ".env")
    return spec


def generate(found, output, interactive):
    if output.is_symlink() or output.exists():
        raise FileExistsError
    base = output.parent.resolve()
    entries = {}
    for repo, domain in found:
        key = "local/" + domain
        path = os.path.relpath(repo, base)
        if path.startswith("~"):
            path = "./" + path
        print(f"{key}  {ascii(path)}")
        spec = configure(domain, path) if interactive else {"setup": "platform"}
        if spec is None:
            continue
        if key in entries:
            raise config.Invalid(f"duplicate domain {domain}. Select one checkout with --interactive")
        if "env_file" in spec and (repo / ".env").is_symlink():
            raise config.Invalid("refusing to map a symlinked .env file")
        entries[key] = {"domain": domain, "local_path": path, **spec}
    if not entries:
        raise config.Invalid("no integrations selected")
    content = yaml.safe_dump({"version": 1, "integrations": entries}, sort_keys=False)
    config.validate(yaml.load(content, Loader=config.Loader), base)
    # Exclusive creation protects both existing plans and dangling symlinks.
    with open(output, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        stream.write(content)
    print(f"Wrote {len(entries)} checks. Review paths and flow steps, then run doctor --config FILE.")


def main(argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest discover", description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument("--output", type=Path, help="create a new local YAML plan (default list only)")
    parser.add_argument("--interactive", "-i", action="store_true",
                        help="choose checks and map user fields to variable names (default output smoketest.yaml)")
    args = parser.parse_args(argv)
    try:
        found = list(components(args.root.expanduser()))
        if not found:
            raise config.Invalid("no valid custom_components/<domain>/manifest.json found")
        if args.output or args.interactive:
            generate(found, args.output or Path("smoketest.yaml"), args.interactive)
        else:
            for repo, domain in found:
                print(f"local/{domain}  {ascii(str(repo))}")
            print(f"Found {len(found)}. Use --interactive to choose checks or --output FILE for platforms.")
        return 0
    except config.Invalid as exc:
        print(f"Cannot discover integrations: {exc}", file=sys.stderr)
    except FileExistsError:
        print("Output exists. Choose a new --output file.", file=sys.stderr)
    except (EOFError, KeyboardInterrupt):
        print("Selection cancelled.", file=sys.stderr)
    except (OSError, RuntimeError, ValueError):
        print("Check directory access and output permissions.", file=sys.stderr)
    return 2
