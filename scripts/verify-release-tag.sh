#!/usr/bin/env bash
# Run only in a full checkout of the triggering ref. Emit the gate last.
set -euo pipefail

tag="$GITHUB_REF_NAME"
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] && [[ "$GITHUB_REF" == "refs/tags/$tag" ]] || {
  echo "Publication requires a stable vMAJOR.MINOR.PATCH tag." >&2
  exit 1
}
version=$(jq -er '.["."]' .release-please-manifest.json)
test "$tag" = "v$version"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git rev-parse "refs/tags/$tag^{commit}")" = "$GITHUB_SHA"
git merge-base --is-ancestor "$GITHUB_SHA" refs/remotes/origin/main

# A tag push can arrive just before Release Please finishes the GitHub release.
for attempt in {1..12}; do
  if latest=$(gh api "repos/$GITHUB_REPOSITORY/releases/latest" --jq .tag_name) && [[ "$latest" == "$tag" ]]; then
    echo "verified=true" >> "$GITHUB_OUTPUT"
    exit 0
  fi
  if (( attempt < 12 )); then sleep 5; fi
done
echo "The tag is not the latest published stable GitHub release." >&2
exit 1
