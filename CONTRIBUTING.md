# Contributing

Use Python 3.11+ and follow the README quick start. Use synthetic data for
tests. Keep personal configuration and vendor credentials out of the repository.

```sh
python scripts/check-version.py
python -m unittest discover -s tests -v
ha-smoketest validate --config examples/collection.yaml
TEST_DOCKER=1 python -m unittest discover -s tests -p test_docker.py -v
```

The last command requires Docker. GitHub Actions checks the Python package,
versions and workflows. CircleCI also exercises the Docker fixture. Run
`actionlint` and `circleci config validate` when changing CI.

## Pull requests

Use [Conventional Commits](https://www.conventionalcommits.org/) for PR titles
and every non-merge commit. For example, `feat(export): add a text format` or
`fix: retain the original run exit code`. Allowed types are feat, fix, docs,
style, refactor, perf, test, build, ci, chore and revert. Scope is optional.
Mark breaking changes with `!` before the colon and describe migration steps.
Keep the conventional title when squash merging.

## Releases

Release Please runs on main and proposes a release PR with a changelog,
`pyproject.toml` version and manifest. We use stable
[SemVer](https://semver.org/) versions. Fixes bump patch, features bump minor,
and breaking changes bump minor before 1.0, major after. Review the generated
diff, validate the package, then merge to create a v-prefixed tag and GitHub
release.

When Release Please creates a new stable release on main, the same workflow
builds the tagged commit for Linux AMD64 and ARM64. Only the publish job
has package write access. It pushes `vX.Y.Z`, `X.Y.Z` and `latest` to
`ghcr.io/<owner>/<repository>`, inspects the index and runs the bundled
validator. PRs and ordinary pushes only test images.

After the first push, review the package visibility in GitHub Packages.
New packages default to private. Make the package public to allow anonymous
pulls, then test the [release image](docs/docker.md#use-a-release-image)
from a signed-out client. If a registry step fails, re-run the failed job
on that release workflow while the release is still the latest.

Maintainers can configure a scoped `RELEASE_PLEASE_TOKEN` to trigger CI on
generated PRs. The fallback GitHub token requires Actions permission to create
PRs and its generated events may require manually starting checks. Release
credentials belong only in the main-branch release workflow.
