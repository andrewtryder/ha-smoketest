"""Find a component without executing checkout or release code."""

import io
from pathlib import Path
import tempfile
from urllib.error import HTTPError
import zipfile

from . import config, runtime
from .config import Invalid


def release_ref(ref):
    repo, pinned, tag = ref.partition("@")
    if not config.matches(config.REPO, repo) or (pinned and not config.matches(config.TAG, tag)):
        raise Invalid("expected OWNER/REPO or OWNER/REPO@TAG")
    return repo, tag or "latest"


def select(names, domain):
    choices = sorted({name for name in names if config.matches(config.NAME, name)})
    if not choices:
        raise Invalid("expected custom_components/<domain>/manifest.json in the repository root")
    if domain is not None:
        if domain not in choices:
            raise Invalid("requested domain not found. Available domains: " + ", ".join(choices[:20]))
        return domain
    if len(choices) > 1:
        raise Invalid("multiple domains found (" + ", ".join(choices[:20]) +
                      "). Use check --domain NAME or init OWNER/REPO=DOMAIN")
    return choices[0]


def checkout_domain(root, domain):
    source = root / "custom_components"
    if source.is_symlink() or not source.is_dir():
        raise Invalid("run check from a repository containing custom_components/ or pass its path")
    try:
        names = (p.name for p in source.iterdir() if not p.is_symlink()
                 and p.is_dir() and (p / "manifest.json").is_file())
        return select(names, domain)
    except OSError as exc:
        raise Invalid("cannot read custom_components. Check permissions") from exc


def checkout(root, components, domain):
    domain = checkout_domain(root, domain)
    try:
        runtime.stage_local(root, components, domain)
    except Exception as exc:
        raise Invalid("check manifest.json syntax and domain, __init__.py and file permissions. "
                      "Symlinks are unsupported") from exc
    return domain


def release(ref, components, domain=None):
    repo, version = release_ref(ref)
    try:
        tag, data = runtime.release_archive(repo, version)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = []
            for item in archive.infolist():
                parts = item.filename.split("/")
                if len(parts) == 4 and parts[1] == "custom_components" and parts[3] == "manifest.json":
                    names.append(parts[2])
        domain = select(names, domain)
        runtime.extract(data, components, domain)
    except Invalid:
        raise
    except HTTPError as exc:
        raise Invalid(f"GitHub HTTP {exc.code}. Check the public release, tag and rate limit") from exc
    except OSError as exc:
        raise Invalid("cannot download or stage the GitHub release. Check network and disk access") from exc
    except Exception as exc:
        raise Invalid("invalid release. Check the tag, manifest domain and __init__.py") from exc
    return repo, domain, tag


def discover_entry(ref):
    with tempfile.TemporaryDirectory() as directory:
        repo, domain, _ = release(ref, Path(directory))
    return repo, domain, release_ref(ref)[1]
