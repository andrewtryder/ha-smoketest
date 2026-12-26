"""Create a standalone, credential-free project from GitHub releases or explicit domains."""

import argparse
from importlib import metadata, resources
from pathlib import Path
import re
import shutil
import sys

import yaml

from .config import Invalid, load
from .discovery import discover_entry


def release_tag():
    # A source checkout may have no distribution metadata or still report
    # the pre-platform version until Release Please prepares the release.
    try:
        version = metadata.version("ha-smoketest")
    except metadata.PackageNotFoundError:
        version = ""
    if re.fullmatch(r"\d+\.\d+\.\d+", version) and tuple(map(int, version.split("."))) >= (0, 3, 0):
        return "v" + version
    return "v0.3.0"


def create(output, entries):
    integrations = {}
    seen = set()
    for entry in entries:
        repo, sep, value = entry.partition("=")
        domain, pinned, tag = value.partition("@")
        if not sep:
            repo, domain, tag = discover_entry(entry)
            pinned = tag != "latest"
        if not domain or (pinned and not tag):
            raise Invalid("expected OWNER/REPO=DOMAIN or OWNER/REPO=DOMAIN@TAG")
        if repo.casefold() in seen:
            raise Invalid("duplicate repository")
        seen.add(repo.casefold())
        spec = {"domain": domain, "setup": "platform"}
        if pinned:
            spec["version"] = tag
        integrations[repo] = spec

    plan = {"version": 1, "homeassistant": {"version": "stable"}, "integrations": integrations}
    templates = resources.files("ha_smoketest").joinpath("templates")
    tag = release_tag()
    # Only remove a directory we just created. Never update an existing project.
    output.mkdir(mode=0o700)
    try:
        path = output / "checks.yaml"
        path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")
        load(path)
        (output / ".circleci").mkdir()
        for name, target in (("circleci.yaml", ".circleci/config.yml"),
                             ("compose.yaml", "compose.yaml"), ("README.md", "README.md")):
            content = templates.joinpath(name).read_text(encoding="utf-8")
            (output / target).write_text(content.replace("@RELEASE@", tag), encoding="utf-8")
        (output / ".gitignore").write_text(
            ".env\n.env.*\n*.env\nsecrets.yaml\nsmoketest.yaml\nresults/\n.run.lock\n",
            encoding="utf-8",
        )
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise


def main(argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest init", description=__doc__)
    parser.add_argument("entries", nargs="+", metavar="OWNER/REPO[=DOMAIN][@TAG]",
                        help="omit =DOMAIN to discover it online, supply it to stay offline")
    parser.add_argument("--output", type=Path, default=Path("ha-checks"), help="new directory (default ha-checks)")
    args = parser.parse_args(argv)
    try:
        create(args.output, args.entries)
    except Invalid as exc:
        print(f"Invalid project: {exc}", file=sys.stderr)
        return 2
    except FileExistsError:
        print("Output already exists. Choose a new directory with --output.", file=sys.stderr)
        return 2
    except OSError:
        print("Cannot create project. Check the parent directory and permissions.", file=sys.stderr)
        return 2
    print(f"Created {args.output}. Platform checks configured: {len(args.entries)}. See README.md inside.")
    return 0
