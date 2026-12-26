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
`pyproject.toml` version and manifest. The initial target is v0.1.0. The
development version is allowed only before the first release. We use stable
[SemVer](https://semver.org/) versions. Fixes bump patch, features bump minor,
and breaking changes bump minor before 1.0, major after. Review the generated
diff, validate the package, then merge to create a v-prefixed tag and GitHub
release. There is no automatic package upload.

Maintainers can configure a scoped `RELEASE_PLEASE_TOKEN` to trigger CI on
generated PRs. The fallback GitHub token requires Actions permission to create
PRs and its generated events may require manually starting checks. Release
credentials belong only in the main-branch release workflow.
