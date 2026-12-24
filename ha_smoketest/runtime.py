"""Fetch standard GitHub releases and own one local Docker container."""

import io
import json
import re
import secrets
import shutil
import stat
import subprocess
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen

import yaml

from .config import TAG

LIMIT = 64 * 1024 * 1024


def extract(data, components, domain):
    """Copy only plain files in the selected component, never archive paths verbatim."""
    target = components / domain
    target.mkdir()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            total = 0
            for item in archive.infolist():
                parts = item.filename.split("/")
                if item.is_dir() or parts[1:3] != ["custom_components", domain]:
                    continue
                total += item.file_size
                kind = stat.S_IFMT(item.external_attr >> 16)
                if (total > LIMIT or kind not in (0, stat.S_IFREG)
                        or len(parts) < 4 or "\\" in item.filename
                        or any(p in ("", ".", "..") for p in parts)):
                    raise ValueError("unsafe release")
                dest = target.joinpath(*parts[3:])
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
        manifest = json.loads((target / "manifest.json").read_bytes())
        if manifest["domain"] != domain or not (target / "__init__.py").is_file():
            raise ValueError("invalid component")
    except BaseException:
        shutil.rmtree(target)
        raise


def download(url, limit):
    request = Request(url, headers={"User-Agent": "ha-smoketest"})
    with urlopen(request, timeout=60) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("response too large")
        return data


def install(repo, spec, components):
    version = spec["version"]
    if version == "latest":
        info = download(f"https://api.github.com/repos/{repo}/releases/latest", 1024 * 1024)
        version = json.loads(info)["tag_name"]
        if not re.fullmatch(TAG, version):
            raise ValueError("unsupported tag")
    data = download(f"https://codeload.github.com/{repo}/zip/refs/tags/{version}", LIMIT)
    extract(data, components, spec["domain"])
    return version


def docker(*args, timeout=60):
    return subprocess.run(
        ["docker", *args], stdout=subprocess.PIPE, check=True, timeout=timeout,
        stderr=subprocess.STDOUT if args[0] == "logs" else subprocess.PIPE,
        encoding="utf-8", errors="replace",
    ).stdout.strip()


@contextmanager
def container(root: Path, settings):
    config = root / "configuration.yaml"
    config.write_text(yaml.safe_dump({
        "homeassistant": {"time_zone": settings["timezone"]},
        "default_config": {},
    }))
    name = "ha-smoketest-" + secrets.token_hex(10)
    image = "ghcr.io/home-assistant/home-assistant:" + settings["version"]
    docker("pull", image, timeout=900)
    created = False
    try:
        docker("create", "--name", name, "--publish", "127.0.0.1::8123",
               "--volume", "/config",
               "--mount", f"type=bind,src={config},dst=/config/configuration.yaml,readonly",
               "--mount", f"type=bind,src={root / 'custom_components'},dst=/config/custom_components,readonly",
               image)
        created = True
        docker("start", name)
        address = docker("port", name, "8123/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", address):
            raise RuntimeError("unexpected published address")
        yield name, "http://" + address
    finally:
        try:
            docker("rm", "--force", "--volumes", name)
        except subprocess.CalledProcessError as exc:
            if created or "No such container" not in exc.stderr:
                raise


def import_component(name, domain):
    docker("exec", "--workdir", "/config", name, "python3", "-c",
           "import importlib, sys; importlib.import_module('custom_components.' + sys.argv[1])",
           domain)


def log_errors(name, domains):
    lines = docker("logs", name)
    return {d for d in domains if re.search(
        rf"^.*\bERROR\b.*\bcustom_components\.{re.escape(d)}\b", lines, re.M)}
