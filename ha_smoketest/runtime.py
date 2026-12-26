"""Stage GitHub releases or local components and own one local Docker container."""

from __future__ import annotations

import io
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import yaml

from .config import TAG
from .reporting import Failure

LIMIT = 64 * 1024 * 1024
_MODULE_RE = re.compile(r"[A-Za-z0-9_.]{1,128}")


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
                if (
                    total > LIMIT
                    or kind not in (0, stat.S_IFREG)
                    or len(parts) < 4
                    or "\\" in item.filename
                    or any(p in ("", ".", "..") for p in parts)
                ):
                    raise ValueError("unsafe release")
                dest = target.joinpath(*parts[3:])
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
        validate_component(target, domain)
    except BaseException:
        shutil.rmtree(target)
        raise


def validate_component(target, domain):
    manifest = json.loads((target / "manifest.json").read_bytes())
    if manifest["domain"] != domain or not (target / "__init__.py").is_file():
        raise ValueError("invalid component")


def stage_local(repo_root, components, domain, env_file=None):
    """Snapshot just the selected component. No checkout or dotenv mount."""
    source = repo_root / "custom_components" / domain
    target = components / domain
    if source.parent.is_symlink() or source.is_symlink() or not source.is_dir():
        raise ValueError("invalid local source")

    private_path = env_file.resolve() if env_file else None

    def ignore(directory, names):
        if any((Path(directory) / name).is_symlink() for name in names):
            raise ValueError("local component contains a symlink")
        return {
            name
            for name in names
            if name.startswith(".")
            or name == "__pycache__"
            or name.endswith((".pyc", ".pyo", ".env"))
            or name in ("secrets.yaml", "secrets.yml")
            or (private_path and (Path(directory) / name).resolve() == private_path)
        }

    def copy_file(src, dst):
        if not stat.S_ISREG(os.lstat(src).st_mode):
            raise ValueError("unsupported local file")
        return shutil.copyfile(src, dst)

    target.mkdir()
    try:
        shutil.copytree(
            source,
            target,
            dirs_exist_ok=True,
            ignore=ignore,
            symlinks=True,
            copy_function=copy_file,
        )
        if any(path.is_symlink() for path in target.rglob("*")):
            raise ValueError("local component contains a symlink")
        validate_component(target, domain)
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
    if "local_path" in spec:
        try:
            stage_local(
                spec["local_path"], components, spec["domain"], spec.get("env_file")
            )
        except Exception as exc:
            message = str(exc)
            if message in (
                "invalid local source",
                "local component contains a symlink",
                "unsupported local file",
                "invalid component",
            ):
                raise Failure(
                    "download_failure",
                    "Invalid local component",
                    f"Local component rejected ({message})",
                ) from exc
            raise Failure(
                "download_failure",
                "Invalid local component",
                "invalid local component",
            ) from exc
        return "local"

    version = spec["version"]
    try:
        if version == "latest":
            info = download(
                f"https://api.github.com/repos/{repo}/releases/latest", 1024 * 1024
            )
            version = json.loads(info)["tag_name"]
            if not isinstance(version, str) or not re.fullmatch(TAG, version):
                raise Failure(
                    "download_failure",
                    "Invalid release tag",
                    "Unsupported release tag in GitHub response",
                )
        data = download(
            f"https://codeload.github.com/{repo}/zip/refs/tags/{version}", LIMIT
        )
        extract(data, components, spec["domain"])
    except Failure:
        raise
    except HTTPError as exc:
        raise Failure(
            "download_failure",
            "Integration download failed",
            f"release HTTP {exc.code}",
            {"http_status": exc.code},
        ) from exc
    except (URLError, OSError, TimeoutError) as exc:
        raise Failure(
            "download_failure",
            "Integration download failed",
            "network error downloading release",
        ) from exc
    except Exception as exc:
        message = str(exc)
        if message in ("response too large", "unsafe release", "invalid component"):
            raise Failure(
                "download_failure",
                "Invalid release archive",
                f"Invalid release archive ({message})",
            ) from exc
        raise Failure(
            "download_failure",
            "Integration download failed",
            "download or invalid release",
        ) from exc
    return version


def docker(*args, timeout=60):
    return subprocess.run(
        ["docker", *args],
        stdout=subprocess.PIPE,
        check=True,
        timeout=timeout,
        stderr=subprocess.STDOUT if args[0] == "logs" else subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
    ).stdout.strip()


@contextmanager
def container(root: Path, settings):
    config = root / "configuration.yaml"
    configuration = {
        "homeassistant": {"time_zone": settings["timezone"]},
        "default_config": {},
    }
    packaged = os.environ.get("HA_SMOKETEST_CONTAINER") == "1"
    if packaged:
        # The daemon cannot bind paths from inside the runner's filesystem.
        # Share only the network namespace and copy the staged public files.
        runner_id = socket.gethostname()
        if not re.fullmatch(r"[a-f0-9]{12}", runner_id):
            raise Failure(
                "ha_startup_failure",
                "Docker runner hostname is invalid",
                "Use Docker's default container hostname",
            )
        configuration["http"] = {"server_host": "127.0.0.1"}
        options = ["--network", f"container:{runner_id}"]
    else:
        options = [
            "--publish", "127.0.0.1::8123",
            "--mount", f"type=bind,src={config},dst=/config/configuration.yaml,readonly",
            "--mount", f"type=bind,src={root / 'custom_components'},dst=/config/custom_components,readonly",
        ]
    config.write_text(yaml.safe_dump(configuration))
    name = "ha-smoketest-" + secrets.token_hex(10)
    image = "ghcr.io/home-assistant/home-assistant:" + settings["version"]
    try:
        docker("pull", image, timeout=900)
    except (subprocess.SubprocessError, OSError) as exc:
        raise Failure(
            "ha_startup_failure",
            "Home Assistant image pull failed",
            "docker pull failed",
        ) from exc

    created = False
    try:
        try:
            docker("create", "--name", name, "--volume", "/config", *options, image)
            created = True
            if packaged:
                docker("cp", str(config), f"{name}:/config/configuration.yaml")
                docker("cp", str(root / "custom_components"), f"{name}:/config/")
        except (subprocess.SubprocessError, OSError) as exc:
            raise Failure(
                "ha_startup_failure",
                "Home Assistant container creation failed",
                "docker create failed",
            ) from exc

        try:
            docker("start", name)
        except (subprocess.SubprocessError, OSError) as exc:
            raise Failure(
                "ha_startup_failure",
                "Home Assistant container start failed",
                "docker start failed",
            ) from exc

        if packaged:
            yield name, "http://127.0.0.1:8123"
            return
        address = docker("port", name, "8123/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", address):
            raise RuntimeError("unexpected published address")
        yield name, "http://" + address
    finally:
        try:
            docker("rm", "--force", "--volumes", name)
        except subprocess.CalledProcessError as exc:
            if created or "No such container" not in (exc.stderr or ""):
                raise


def import_component(name, domain, *, install_requirements=False, timeout=60):
    """Optionally resolve dependencies in the disposable container without starting a flow."""
    script = (
        "import importlib, sys\n"
        "try:\n"
        "    if sys.argv[2] == 'install':\n"
        "        import asyncio, json, pathlib\n"
        "        path = pathlib.Path('custom_components') / sys.argv[1] / 'manifest.json'\n"
        "        requirements = json.loads(path.read_text()).get('requirements', [])\n"
        "        if requirements:\n"
        "            from homeassistant.core import HomeAssistant\n"
        "            from homeassistant.requirements import async_process_requirements\n"
        "            async def prepare():\n"
        "                hass = HomeAssistant('/config')\n"
        "                await async_process_requirements(hass, sys.argv[1], requirements, is_built_in=False)\n"
        "            asyncio.run(prepare())\n"
        "    importlib.import_module('custom_components.' + sys.argv[1])\n"
        "except BaseException as exc:\n"
        "    detail = type(exc).__name__\n"
        "    missing = getattr(exc, 'name', None)\n"
        "    if isinstance(exc, ModuleNotFoundError) and isinstance(missing, str):\n"
        "        detail += ':' + missing\n"
        "    print(detail)\n"
        "    sys.exit(1)\n"
    )
    try:
        docker("exec", "--workdir", "/config", name, "python3", "-c", script, domain,
               "install" if install_requirements else "skip", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise Failure("import_failure", "Import failure", "Dependency installation or import timed out") from exc
    except subprocess.CalledProcessError as exc:
        raw = (exc.stdout or "").strip().splitlines()
        summary = raw[-1] if raw else ""
        if ":" in summary:
            err_type, mod = summary.split(":", 1)
            if _MODULE_RE.fullmatch(err_type) and _MODULE_RE.fullmatch(mod):
                raise Failure(
                    "import_failure",
                    "Import failure",
                    f"Import failed ({err_type}: {mod})",
                    {"error_type": err_type, "missing_module": mod},
                ) from exc
        if _MODULE_RE.fullmatch(summary):
            raise Failure(
                "import_failure",
                "Import failure",
                f"Import failed ({summary})",
                {"error_type": summary},
            ) from exc
        raise Failure(
            "import_failure",
            "Import failure",
            "Import failed in Home Assistant container",
        ) from exc


def scan_log_errors(name, domains) -> dict[str, dict[str, Any]]:
    """Return sanitized per-domain ERROR counts and logger names from Docker logs."""
    if not domains:
        return {}
    lines = docker("logs", name)
    domain_alt = "|".join(re.escape(d) for d in domains)
    pattern = re.compile(
        rf"^.*\bERROR\b.*\b(?P<logger>custom_components\.(?P<domain>{domain_alt})(?:\.[A-Za-z0-9_]+)*)\b",
        re.M,
    )
    counts: dict[str, int] = {}
    loggers: dict[str, set[str]] = {}
    for match in pattern.finditer(lines):
        domain = match.group("domain")
        logger = match.group("logger")
        counts[domain] = counts.get(domain, 0) + 1
        loggers.setdefault(domain, set()).add(logger)
    return {
        domain: {
            "count": counts[domain],
            "loggers": sorted(loggers[domain]),
        }
        for domain in counts
    }


def log_errors(name, domains):
    """Backward-compatible set of domains that logged ERROR lines."""
    return set(scan_log_errors(name, domains))
