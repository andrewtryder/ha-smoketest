"""Add GitHub Actions to a checkout or create a standalone monitoring project."""

import argparse
from importlib import metadata, resources
from pathlib import Path
import re
import shutil
import sys
import tempfile

import yaml

from .config import REPO, Invalid, load, matches
from .discovery import checkout, discover_entry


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


def github_actions(root, domain, repo, ref, weekly=False):
    """Generate a single offline workflow without modifying existing user files."""
    if repo is not None and not matches(REPO, repo):
        raise Invalid("--repo expects OWNER/REPO")
    if ref is not None and not re.fullmatch(r"[a-f0-9]{40}", ref):
        raise Invalid("--action-ref expects a full lowercase Git commit SHA")
    if root.is_symlink():
        raise Invalid("choose a checkout directory without a symlink")
    with tempfile.TemporaryDirectory() as tmp:
        domain = checkout(root, Path(tmp), domain)

    if not ref:
        tag = release_tag()
        ref = tag if tuple(map(int, tag[1:].split("."))) >= (0, 5, 0) else "v0.5.0"
    if weekly and ref.startswith("v") and tuple(map(int, ref[1:].split("."))) < (0, 8, 0):
        raise Invalid("weekly matrices require v0.8.0 or --action-ref with a reviewed matrix commit")
    name = "weekly.yaml" if weekly else "github-actions.yaml"
    template = resources.files("ha_smoketest").joinpath("templates", name)
    content = template.read_text(encoding="utf-8").replace("ACTION_REF", ref).replace("@DOMAIN@", domain)
    folder = root
    for name in (".github", "workflows"):
        folder /= name
        if folder.is_symlink():
            raise Invalid("refusing to write through a symlink in .github/workflows")
        folder.mkdir(exist_ok=True)
    workflow = folder / ("ha-smoketest-weekly.yml" if weekly else "ha-smoketest.yml")
    try:
        with workflow.open("x", encoding="utf-8") as out:
            out.write(content)
    except FileExistsError as exc:
        raise Invalid(f"{workflow} already exists. Review it before replacing it.") from exc
    if weekly:
        print(f"Created {workflow} for {domain} using {ref} (weekly stable, beta and previous).")
        return
    print(f"Created {workflow} for {domain} using {ref} (stable and beta).")
    if ref == "v0.5.0":
        print("This release predates job summaries. Use --action-ref with a reviewed commit to preview them.")
    url = f"https://github.com/{repo or 'OWNER/REPO'}/actions/workflows/{workflow.name}"
    print("Optional README badge" + ("" if repo else " (replace OWNER/REPO)") + "\n"
          f"[![HA compatibility]({url}/badge.svg?event=push)]({url})")


def main(argv):
    parser = argparse.ArgumentParser(prog="ha-smoketest init", description=__doc__)
    parser.add_argument("entries", nargs="*", metavar="OWNER/REPO[=DOMAIN][@TAG]",
                        help="omit =DOMAIN to discover it online, supply it to stay offline")
    parser.add_argument("--output", type=Path, help="new project (default ha-checks) or existing Actions checkout (default .)")
    parser.add_argument("--github-actions", action="store_true", help="add stable and beta checks to an integration checkout")
    parser.add_argument("--weekly", action="store_true",
                        help="generate a separate weekly compatibility matrix with --github-actions")
    parser.add_argument("--repo", metavar="OWNER/REPO", help="GitHub Actions badge destination")
    parser.add_argument("--domain", help="GitHub Actions component for a multi-integration checkout")
    parser.add_argument("--action-ref", metavar="SHA", help="pin the action to a reviewed commit instead of the installed release")
    args = parser.parse_args(argv)
    try:
        if args.github_actions:
            if args.entries:
                raise Invalid("use --output for the checkout path and --repo for the badge")
            github_actions(args.output or Path.cwd(), args.domain, args.repo, args.action_ref, args.weekly)
            return 0
        if args.weekly:
            raise Invalid("--weekly requires --github-actions")
        if any(value is not None for value in (args.repo, args.domain, args.action_ref)):
            raise Invalid("--repo, --domain and --action-ref require --github-actions")
        if not args.entries:
            raise Invalid("supply at least one repository or use --github-actions")
        output = args.output or Path("ha-checks")
        create(output, args.entries)
    except Invalid as exc:
        print(f"Invalid project: {exc}", file=sys.stderr)
        return 2
    except FileExistsError:
        print("Output already exists. Choose a new directory with --output.", file=sys.stderr)
        return 2
    except OSError:
        print("Cannot create project. Check the parent directory and permissions.", file=sys.stderr)
        return 2
    print(f"Created {output}. Platform checks configured: {len(args.entries)}. See README.md inside.")
    return 0
