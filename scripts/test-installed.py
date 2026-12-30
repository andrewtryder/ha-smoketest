"""Black-box acceptance from a fresh directory, using only an installed CLI."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile


def exercise(root, *args, expected=0):
    process = subprocess.run([sys.argv[1], *args], cwd=root, capture_output=True, text=True, timeout=30)
    if process.returncode != expected or "PRIVATE" in process.stdout + process.stderr:
        raise SystemExit(f"Installed {args[0]} failed acceptance (exit {process.returncode})")


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / ".env").write_text("TEST_TOKEN=PRIVATE")
    (root / "smoketest.yaml").write_text("invalid: [PRIVATE")
    for name in ("station", "rain"):
        source = root / "custom_components" / name
        source.mkdir(parents=True)
        manifest = source / "manifest.json"
        manifest.write_text(json.dumps({"domain": name}))
        (source / "__init__.py").write_text("raise RuntimeError('PRIVATE')")
        exercise(root, "check", "--dry-run", expected=0 if name == "station" else 2)
    exercise(root, "check", "--domain", "rain", "--matrix", "--dry-run")
    manifest.write_text("{PRIVATE")
    exercise(root, "check", "--domain", "rain", "--dry-run", expected=2)
    exercise(root, "check", "--domain", "station", "--dry-run")
    if (root / "smoketest-results").exists():
        raise SystemExit("Dry run wrote results")

    # Existing artifacts can be rendered on a machine without Docker.
    (root / "summary.json").write_text(json.dumps({
        "schema_version": "1.1", "exit_code": 1, "status": "FAIL",
        "homeassistant_target": "stable", "results": [{
            "domain": "station", "status": "FAIL", "check_type": "platform",
            "failure_category": "import_failure", "diagnostics": {}, "reason": "PRIVATE"
        }],
    }))
    exercise(root, "report", "summary.json")
    html = (root / "report.html").read_text()
    if "station" not in html or "Check imports" not in html or "PRIVATE" in html:
        raise SystemExit("Installed report lost diagnostic guidance or included private data")
    print("Installed CLI passed single, multiple, broken checkout and offline report checks.")
