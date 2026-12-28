# Contributing

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) with
Python 3.11+ in the runner checkout. Use synthetic data for tests.
Keep personal configuration and vendor credentials out of the repository.

```sh
uv sync --locked
uv run --locked python scripts/check-version.py
uv run --locked python -m unittest discover -s tests -v
uv run --locked ha-smoketest validate --config examples/collection.yaml
TEST_DOCKER=1 uv run --locked python -m unittest discover -s tests -p test_docker.py -v
bash scripts/test-compose.sh
```

The last two commands require Docker. The Compose test uses only the bundled
fixture and removes its project and locally built test image on exit.
Run `actionlint` and `circleci config validate` when changing CI.

### Dependency updates

CI, the reusable GitHub Action and the Docker build use `uv.lock`. The
Docker build also selects the `docker` group for time zone data. To update
a dependency, edit its range in `pyproject.toml` if necessary, run
`uv lock --upgrade-package NAME`, review the diff and commit the lockfile
with the change. Run `uv lock --check` to verify it without modifying it.

When updating uv itself, keep the version in the workflows, `action.yml`,
`Dockerfile` and CircleCI in sync. Update the Linux x86_64 archive checksum
in CircleCI from the corresponding upstream release.

## Pull requests

Use [Conventional Commits](https://www.conventionalcommits.org/) for PR titles
and every non-merge commit. For example, `feat(export): add a text format` or
`fix: retain the original run exit code`. Allowed types are feat, fix, docs,
style, refactor, perf, test, build, ci, chore and revert. Scope is optional.
Mark breaking changes with `!` before the colon and describe migration steps.
Keep the conventional title when squash merging.

## Releases

Release Please runs on main and proposes a release PR with a changelog,
`pyproject.toml` version, editable project version in `uv.lock` and manifest. We use stable
[SemVer](https://semver.org/) versions. Fixes bump patch, features bump minor,
and breaking changes bump minor before 1.0, major after. Review the generated
diff, validate the package, then merge to create a v-prefixed tag and GitHub
release.

A push to `main` runs Release Please. A separate run of
`release-please.yml` on the new `vX.Y.Z` tag handles publication.
The tag must match the version in the manifest, package and lockfile.
The workflow verifies the triggering commit against the tag and main history
and checks that GitHub lists it as the latest stable release. Deleted and
force-updated tags cannot start the publication jobs.

The tag run builds Docker images for Linux AMD64 and ARM64. Only the Docker job
has package write access. It pushes `vX.Y.Z`, `X.Y.Z` and `latest` to
`ghcr.io/<owner>/<repository>`, inspects the index and runs the bundled
validator. PRs and ordinary pushes only test images.

After the first push, review the package visibility in GitHub Packages.
New packages default to private. Make the package public to allow anonymous
pulls, then test the [release image](docs/docker.md#use-a-release-image)
from a signed-out client. If a registry step fails, re-run the failed job
on that release workflow while the release is still the latest.

With a scoped `RELEASE_PLEASE_TOKEN`, the tag push starts the tag run
directly. When Release Please uses the default GitHub token, GitHub suppresses
the resulting push trigger. In that case only, the `dispatch-tag` job uses
`actions: write` to request the same workflow at the new tag with
`publish=true`. It runs without a checkout or access to the PyPI environment.
The default token also needs permission to create PRs, and generated PRs
may require manually starting checks.

## Documentation

Edit the guides directly in `docs/`. GitHub Pages can build the same
Markdown with the branded Jekyll layout. To publish after review, select
**Settings → Pages → Deploy from a branch → main → /docs** in the repository.
Update `guides` in `docs/_config.yml` when adding a page. Keep links
between guides relative and link files outside `docs/` to GitHub.

## Python distributions

Run `bash scripts/test-distributions.sh` in a clean checkout with uv and
Python 3.11+. It builds a source distribution and wheel, installs each
outside the checkout and checks the CLI and templates. It leaves both
packages in a new `dist/` directory. PR jobs have read-only permissions.

Before the first upload, use [PyPI account publishing](https://pypi.org/manage/account/publishing/)
to add a pending GitHub publisher. For an existing project you own, use its
Publishing settings instead.

| Setting | Value |
| --- | --- |
| PyPI project | `ha-smoketest` |
| Owner | `andrewtryder` |
| Repository | `ha-smoketest` |
| Workflow filename | `release-please.yml` |
| Environment | `pypi` |

A pending publisher does not reserve the name. Protect the GitHub `pypi`
environment with required reviewers and a **tag** rule matching `v*`.
No branches should be allowed. The workflow filename, environment and
OIDC publisher stay the same for both tag triggers. No static PyPI token
is needed.

The workflow checks the release commit, tag, distribution metadata, archive
contents and fresh installs. It records SHA-256 checksums and stops if the
version is already on PyPI or the lookup fails. After Docker verification,
review the checksums in the Actions summary before approving the `pypi`
deployment. The publishing job downloads the validated artifacts, verifies
their checksums and publishes via OIDC. Only this job gets an ID token.
For validation alone, use the Tests workflow on a PR or manually run
Release Please with `publish` unchecked. A manual run never creates a release.
To recover a missed tag trigger, first confirm no publication is running and
select the latest stable release tag with `publish` checked. This starts
**both** Docker and Python publication, including Docker's `latest` tag.
For a failed PyPI upload, prefer retrying only the failed jobs after
checking which artifacts already exist.

Verify both artifacts and run
`uvx --from ha-smoketest==X.Y.Z ha-smoketest check --dry-run` in a
trusted integration checkout. If publication fails, inspect PyPI and the
original workflow before retrying. Never replace an existing version.
