# Check your integration before release

Use a trusted checkout with a standard HACS layout. The runner checks the
working tree, including uncommitted changes. It never needs your home
Home Assistant URL or token. The preview steps below require the report branch or v0.9.0.

## How the checks work together

Consider a weather integration that exposes a temperature sensor.
Each check answers a different question about the same release.

| Check | Example of a problem it can catch |
| --- | --- |
| [HACS Action](https://www.hacs.xyz/docs/publish/action/) | The repository is missing `hacs.json`. |
| [Hassfest](https://contributors.home-assistant.io/blog/2020/04/16/hassfest/) | The integration manifest contains an invalid domain. |
| [pytest](https://docs.pytest.org/en/stable/) | A conversion test catches a bug where 32 °F becomes 32 °C instead of 0 °C. |
| [ha-smoketest platform check](github-actions.md) | A Home Assistant beta removes a class that `sensor.py` imports. |
| [ha-smoketest setup flow](#go-beyond-imports) | The vendor changes authentication and a fresh setup can no longer sign in. |

**On pull requests**, keep HACS, Hassfest and your pytest suite. Add
`ha-smoketest check --ha stable --ha beta` to exercise the checkout in
each Home Assistant image. Compare the resolved versions before claiming
coverage of two builds. Both tags can point to the same image.

**After release**, a vendor can change its API while every import still
succeeds. A pytest test using a recorded response will keep seeing the old
data. If you need to detect that change, [schedule a private run](ci.md)
against a trusted release with a test account and require the temperature
sensor to report a value. Keep credentials out of pull request jobs.
Look for `PASS` on that flow. `PLATFORM_OK` covers imports only.

## Install the CLI

Use Python 3.11 or newer and [uv](https://docs.astral.sh/uv/getting-started/installation/).
The published v0.7.0 Git tag supports basic platform checks. For the v0.9.0
preview, install from a local checkout of the feature branch in a separate
virtual environment. Replace both paths with your own.

```sh
uv venv ~/.venvs/ha-smoketest-preview
uv pip install --python ~/.venvs/ha-smoketest-preview/bin/python /path/to/ha-smoketest
source ~/.venvs/ha-smoketest-preview/bin/activate
cd /path/to/my-integration
ha-smoketest doctor --checkout .
ha-smoketest check --dry-run
ha-smoketest check --html
```

Open `smoketest-results/report.html` and look for `PLATFORM_OK` beside
your domain. If discovery lists more than one integration, append
`--domain my_domain` to each command. See [troubleshooting](troubleshooting.md)
for the most common setup failures.

Once v0.9.0 is available on PyPI, use `uvx ha-smoketest check --html`
for a single check or `uv tool install ha-smoketest` for repeated use.

## Run from a source checkout

Use the locked environment to develop ha-smoketest or run the bundled
examples. Home Assistant installs the integration's own requirements
inside the disposable container.

```sh
git clone https://github.com/andrewtryder/ha-smoketest.git
cd ha-smoketest
uv sync --locked
uv run --locked ha-smoketest validate --config smoketest.example.yaml
```

To check a sibling project, run `uv run --locked ha-smoketest check ../my-integration`.
To try the public USCCB and Eversource setup flows instead, run
`uv run --locked ha-smoketest run --config smoketest.example.yaml`.
Both examples work without vendor credentials. See the [example plans](monitoring.md#daily-collection)
for a larger collection.

## Local checkout

Install [the CLI](#install-the-cli) once. From the
directory containing `custom_components/`, run

```sh
ha-smoketest check --dry-run
ha-smoketest check
```

The first command validates the folder, manifest domain and package layout
without Docker. The second starts Home Assistant stable, installs manifest
requirements and imports your package, config flow and detected platforms.
It uses the platform inventory of the selected Home Assistant version.
It ignores `smoketest.yaml` and does not load dotenv files or submit a login.
Importing integration code and installing dependencies can still contact
external services. Review both first.

| Goal | Command |
| --- | --- |
| Check a different checkout | `ha-smoketest check ../my-integration` |
| Select one of several components | `ha-smoketest check --domain my_domain` |
| Catch a removed platform | `ha-smoketest check --module sensor --module switch` |
| Test just the package and dependencies | `ha-smoketest check --import-only` |
| Try a public release | `ha-smoketest check --github OWNER/REPO@TAG` |
| Compare tags on the same snapshot | `ha-smoketest check --ha stable --ha beta` |

For a public repository, omit `@TAG` to use its latest GitHub release.
Discovery inspects the tag's source archive, so even a remote dry run needs
network access. Repositories that only ship built release assets can use
a local directory containing the assembled `custom_components/` tree.

Open `smoketest-results/summary.json` after a single check. With two or more
tags each gets a fresh container and its own `smoketest-results/<tag>/summary.json`.
Use `--results-dir PATH` to change the parent directory. Check the actual HA
version in each report. Different tags can point to the same build.
Exit 0 means every selected check passed, 1 indicates a check failure, and
2 indicates input or infrastructure trouble. Discovery errors happen before
reporting. Use a fresh output directory in CI to avoid reading an old result.

## Compatibility matrix

With v0.8.0, run from a trusted integration checkout with Docker running.
After publication, `uvx ha-smoketest check --matrix` runs the PyPI package
without a permanent installation. For development use the source checkout
and `uv run --locked ha-smoketest check ../my-integration --matrix`.

```sh
ha-smoketest check --matrix
ha-smoketest check --matrix --ha stable --ha beta --ha 2026.9.1 --junit
ha-smoketest check --matrix --ha previous --ha dev --dry-run
```

The default matrix selects stable, beta and previous. Supplying any
`--ha` replaces the list. In matrix mode, `previous` selects the highest
stable patch of the calendar month before the newest stable Home Assistant
Core release in the latest 100 GitHub releases. For example, with January
2027 current it selects the last stable December 2026 patch. Use a specific
tag for reproducible comparisons or to avoid this GitHub lookup.
A local dry run validates the checkout without resolving tags or running Docker.

Each tag is pulled in order. Checks run by immutable registry digest on the
same host against the same integration snapshot. Matching digests reuse
the first result, including failures. Different digests always run separately,
even if Home Assistant reports the same version. A missing release, pull
failure or missing digest produces an error and other targets continue.
This mode only checks imports. Keep vendor flows in a separate trusted job.

Read `smoketest-results/matrix.json` first. Its ordered `targets` include
the requested target, resolved tag, digest, observed HA version, status,
exit code and `reused_from`. Follow that field to the original target's
`summary.json` and optional `junit.xml`. Unresolved images have no new
per-target report. Use a fresh directory to avoid stale output. The largest
exit code wins (0 pass, 1 failure, 2 error). For baselines or
`--clean-on-success`, run individual checks without `--matrix`.

## GitHub Actions

With v0.6.0 or later, [generate a stable and beta workflow](github-actions.md)
with `ha-smoketest init --github-actions`. The action also adds
a job summary with a reproduction command and fixed troubleshooting hints.

Prefer a single target? Add the following to `.github/workflows/smoke.yml` in your integration.
Use a disposable GitHub-hosted Linux runner with Docker and Python 3.11+.
The action installs the runner from its own lockfile in a temporary
environment. It tests the checked-out code on every pull request and needs no
vendor secrets. Avoid running untrusted pull requests on your own Docker host.

```yaml
name: Home Assistant smoke test
on: [pull_request, workflow_dispatch]
permissions:
  contents: read
jobs:
  smoke:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: andrewtryder/ha-smoketest@v0.7.0
        id: smoke
```

The optional inputs are `path` (default `.`), `domain` (auto-detected) and
`ha` (default `stable`). Use a job matrix with `fail-fast: false` and
`ha: [stable, beta]`, then set the action's `with.ha` to the matrix variable
to compare both. Use `steps.smoke.outputs.summary` for the JSON report and
`steps.smoke.outputs.junit` for JUnit XML. Collect available reports in a
subsequent step on the same runner with `if: always()` to include failures.
Pin actions to reviewed commit SHAs when adopting them.

## Docker

Run from your integration checkout on a trusted Linux host. The runner
needs control of the Docker daemon. The component directory is mounted
read-only and the report goes to the host's `smoketest-results/` directory.

```sh
mkdir -p smoketest-results
docker run --rm --init --stop-timeout 45 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$PWD/custom_components:/work/custom_components:ro" \
  -v "$PWD/smoketest-results:/results" \
  ghcr.io/andrewtryder/ha-smoketest:v0.7.0 check
```

## Go beyond imports

To verify actual logins, setup and entities, configure the integration's
[flow steps and expectations](configuration.md) in a private plan.
Validate required variable names before contacting a service.

```sh
ha-smoketest check-env --only OWNER/REPO
ha-smoketest run --only OWNER/REPO
ha-smoketest run --isolate
```

Choose the single-repository run **or** the isolated suite. The latter
starts a fresh HA instance per selected integration, sequentially, and
writes one report. A failed check allows the next integration to run.
Infrastructure errors stop the suite. The runner and Docker host are still
shared. Use separate jobs for different trust levels. Review account
lockouts, webhooks and session effects before live tests. Configured runs
accept a single `--ha TAG` override to avoid repeating logins by accident.

For daily checks of released integrations, [generate a CircleCI or Compose
project](standalone.md). Monitoring remains optional.
