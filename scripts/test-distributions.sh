#!/usr/bin/env bash
# Run from the source root. Build the wheel from the source distribution.
set -euo pipefail
python3 scripts/check-version.py
version=$(python3 -c 'import json; print(json.load(open(".release-please-manifest.json"))["."])')
if [[ -n "${TAG:-}" && "$TAG" != "v$version" ]]; then
  echo "Release tag and package version disagree." >&2
  exit 1
fi
root=$PWD
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
uv build --out-dir "$work/dist"
python3 scripts/verify_distributions.py "$work/dist"
uvx twine check --strict "$work/dist/"*.whl "$work/dist/"*.tar.gz
mkdir -p "$work/demo/custom_components"
cp -R tests/fixtures/smoke_demo "$work/demo/custom_components/"
cd "$work"
for artifact in "dist/ha_smoketest-$version-py3-none-any.whl" "dist/ha_smoketest-$version.tar.gz"; do
  env="$work/${artifact##*.}"
  uv venv "$env"
  uv pip install --no-cache --python "$env/bin/python" "$artifact"
  "$env/bin/python" -I -c 'from importlib.metadata import version; import sys; assert version("ha-smoketest") == sys.argv[1]' "$version"
  "$env/bin/python" -I "$root/scripts/test-installed.py" "$env/bin/ha-smoketest"
  "$env/bin/ha-smoketest" check demo --matrix --dry-run
  "$env/bin/ha-smoketest" init owner/demo=smoke_demo --output "$env/project"
  "$env/bin/ha-smoketest" validate --config "$env/project/checks.yaml"
  cp -R demo "$env/checkout"
  "$env/bin/ha-smoketest" init --github-actions --weekly --output "$env/checkout" --action-ref "$(printf '%040d' 1)"
done
mkdir "$root/dist"
cp dist/*.whl dist/*.tar.gz "$root/dist/"
