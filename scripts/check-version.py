"""Verify the SemVer release and the Python package agree."""
import json
import re
import tomllib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / ".release-please-manifest.json").read_text())["."]
package = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", manifest):
    raise SystemExit("Expected a stable MAJOR.MINOR.PATCH release version")
# Before the first release the package has a PEP 440 development version.
if package != ("0.1.0.dev0" if manifest == "0.0.0" else manifest):
    raise SystemExit("Package and Release Please versions disagree")
lock = tomllib.loads((root / "uv.lock").read_text())
versions = [item["version"] for item in lock["package"] if item["name"] == "ha-smoketest"]
if versions != [package]:
    raise SystemExit("uv.lock and package versions disagree. Run uv lock.")
