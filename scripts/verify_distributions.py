"""Inspect both archives without installing or executing their contents."""

from email import message_from_bytes
from pathlib import Path, PurePosixPath
import sys
import tarfile
import tomllib
import zipfile


def check_paths(names):
    for name in names:
        path = PurePosixPath(name)
        if (path.is_absolute() or ".." in path.parts
                or any(p.startswith(".env") or p in {
                    ".git", ".github", ".circleci", ".storage", "__pycache__", "tests",
                    "scripts", "secrets.yaml", "smoketest.yaml", "smoketest-results",
                } for p in path.parts)
                or path.suffix in {".pyc", ".log", ".pem", ".key"}):
            raise SystemExit(f"Unexpected distribution path: {name!r}")


def verify(folder):
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    version = project["version"]
    base = f"ha_smoketest-{version}"
    with zipfile.ZipFile(folder / f"{base}-py3-none-any.whl") as wheel:
        check_paths(wheel.namelist())
        metadata = wheel.read(f"{base}.dist-info/METADATA")
    with tarfile.open(folder / f"{base}.tar.gz") as source:
        check_paths(source.getnames())
        info = source.extractfile(f"{base}/PKG-INFO")
        if info is None:
            raise SystemExit("Missing source metadata")
        source_metadata = info.read()
    for raw in (metadata, source_metadata):
        fields = message_from_bytes(raw)
        if (fields["Name"] != "ha-smoketest" or fields["Version"] != version
                or fields["Requires-Python"] != project["requires-python"]
                or fields["License-Expression"] != "MIT"
                or "LICENSE" not in fields.get_all("License-File", [])):
            raise SystemExit("Distribution metadata does not match the project")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
