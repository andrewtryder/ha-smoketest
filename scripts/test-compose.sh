#!/usr/bin/env bash
# Real end-to-end test with the bundled component. No external vendor logins.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
export COMPOSE_PROJECT_NAME="ha-smoketest-test-$$"
export HA_SMOKETEST_CONFIG="$tmp/config.yaml"
export HA_SMOKETEST_RESULTS="$tmp/results"
cleanup() {
  docker compose down --remove-orphans
  rm -rf "$tmp"
}
trap cleanup EXIT
mkdir -p "$tmp/demo/custom_components" "$tmp/results"
cp -R tests/fixtures/smoke_demo "$tmp/demo/custom_components/"
cat > "$HA_SMOKETEST_CONFIG" <<'YAML'
version: 1
integrations:
  local/demo:
    domain: smoke_demo
    local_path: /demo
    flow_steps:
      - step: user
        value: 42
YAML

docker compose config --quiet
docker compose build smoke
docker compose run --rm -T -v "$tmp/demo:/demo:ro" smoke
python3 - "$HA_SMOKETEST_RESULTS/summary.json" <<'PY'
import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
assert report["exit_code"] == 0 and report["status"] == "PASS"
row, = report["results"]
assert row["domain"] == "smoke_demo" and row["entities"]["healthy"] == 1
print("Compose fixture passed on Home Assistant", report["homeassistant_version"])
PY
# Validate exit propagation for a bad configuration without pulling HA again.
echo 'version: 0' > "$HA_SMOKETEST_CONFIG"
rc=0
docker compose run --rm -T smoke validate || rc=$?
test "$rc" = 2
