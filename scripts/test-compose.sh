#!/usr/bin/env bash
# Real end-to-end test with the bundled component. No external vendor logins.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
export COMPOSE_PROJECT_NAME="ha-smoketest-test-$$"
export HA_SMOKETEST_CONFIG="$tmp/config.yaml"
export HA_SMOKETEST_RESULTS="$tmp/results"
cleanup() {
  docker compose down --remove-orphans --volumes --rmi local || echo "Compose cleanup failed" >&2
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
# Run the configuration-free command in the packaged runner. No checkout config mount needed.
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$tmp/demo/custom_components:/work/custom_components:ro" \
  -v "$tmp/results:/results" "$COMPOSE_PROJECT_NAME-smoke" check
python3 - "$tmp/results/summary.json" <<'PYTHON'
import json
import sys
from pathlib import Path

row, = json.loads(Path(sys.argv[1]).read_text())["results"]
assert row["status"] == "PLATFORM_OK" and row["domain"] == "smoke_demo"
PYTHON

# Validate exit propagation for a bad configuration without pulling HA again.
echo 'version: 0' > "$HA_SMOKETEST_CONFIG"
rc=0
docker compose run --rm -T smoke validate || rc=$?
test "$rc" = 2

# Generate from the installed wheel in the image, then exercise the standalone
# project's exact hosted command against a local fixture instead of GitHub.
image="$COMPOSE_PROJECT_NAME-smoke"
docker run --rm --user "$(id -u):$(id -g)" -v "$tmp:/out" "$image" \
  init local/demo=smoke_demo --output /out/project
(
  cd "$tmp/project"
  export COMPOSE_PROJECT_NAME="standalone-$$" SMOKE_RUNNER=circleci SMOKE_RESULTS="$tmp/standalone-results"
  trap 'docker compose down --remove-orphans' EXIT
  # Use our just-built runner instead of fetching an unpublished release.
  # Compose merges the override on both macOS and Linux.
  printf 'services:\n  smoke:\n    image: "%s"\n' "$image" > compose.override.yaml
  echo '    local_path: /demo' >> checks.yaml
  mkdir "$SMOKE_RESULTS"
  docker compose config --quiet
  docker compose run --rm -T smoke validate
  docker compose run --rm -T -v "$tmp/demo:/demo:ro" smoke
  test -s "$SMOKE_RESULTS/metrics.prom"
  python3 - "$SMOKE_RESULTS/summary.json" <<'PY'
import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
assert report["environment"] == "circleci"
assert report["results"][0]["status"] == "PLATFORM_OK"
PY
)
