# ha-smoketest

<img src="docs/assets/icon.png" width="112" height="112" alt="ha-smoketest logo">

I maintain a bunch of Home Assistant custom integrations, and it’s hard to
keep track of which ones still work. I built **ha-smoketest** so I can check
them every day and get notified when one breaks.

One command starts a disposable Home Assistant container, installs the
selected integrations, runs the checks, writes a JSON report and tears it
all down. Your home instance stays untouched. To get alerts, turn on failed
build notifications in your CI service or [connect your monitoring](docs/monitoring.md).

[![Latest release](https://img.shields.io/github/v/release/andrewtryder/ha-smoketest?style=flat-square)](https://github.com/andrewtryder/ha-smoketest/releases/latest)
[![Validation on main](https://img.shields.io/github/actions/workflow/status/andrewtryder/ha-smoketest/test.yml?branch=main&style=flat-square&label=validation)](https://github.com/andrewtryder/ha-smoketest/actions/workflows/test.yml)
[![License](https://img.shields.io/github/license/andrewtryder/ha-smoketest?style=flat-square)](LICENSE)

[Documentation](https://github.com/andrewtryder/ha-smoketest/tree/main/docs) · [Examples](examples/) · [Releases](https://github.com/andrewtryder/ha-smoketest/releases)

## Test your HACS integration

From the directory containing `custom_components/`, run one command with
[uv](https://docs.astral.sh/uv/getting-started/installation/) and Docker.

```sh
uvx --from git+https://github.com/andrewtryder/ha-smoketest.git@v0.5.0 ha-smoketest check
```

The runner finds `custom_components/<domain>/manifest.json`, installs its
requirements inside Home Assistant and imports the package, config flow
and detected platforms. **PLATFORM_OK** confirms those imports. This check
needs no YAML or vendor login and leaves setup and entity checks for
[configured runs](#test-your-own-integrations). Only test trusted code.

For repeated use, install the CLI once. The remaining examples assume
`ha-smoketest` is on your PATH.

```sh
uv tool install git+https://github.com/andrewtryder/ha-smoketest.git@v0.5.0
ha-smoketest check --ha stable --ha beta
ha-smoketest check --github andrewtryder/ha-eversource
```

[Set up GitHub Actions](docs/github-actions.md) ·
[Run with just Docker](docs/developers.md#docker) ·
[Read the results](docs/results.md)

## Why use ha-smoketest alongside HACS, Hassfest and pytest?

| Tool | Question it answers |
| --- | --- |
| [HACS Action](https://www.hacs.xyz/docs/publish/action/) | Does the repository meet HACS distribution requirements? |
| [Hassfest](https://contributors.home-assistant.io/blog/2020/04/16/hassfest/) | Do the manifest and other integration metadata follow Home Assistant's rules? |
| [pytest](https://docs.pytest.org/en/stable/) | Does the integration behave as expected in the scenarios you test? |
| `ha-smoketest check` | Can a fresh Home Assistant container install the dependencies and import the integration's modules? |
| `ha-smoketest run` with a configured flow | Can the integration complete setup and get the required entities reporting data? |

Keep your existing checks. Add `check` to pull requests without vendor
credentials. If a vendor changes its login process overnight, a
scheduled private flow can catch the failure even when your code hasn't
changed. [See what each check catches](docs/developers.md#how-the-checks-work-together).

## Check pull requests on stable and beta

With the development checkout or v0.6.0+, run this in your HACS repository.

```sh
ha-smoketest init --github-actions --repo OWNER/REPO
```

Commit the generated workflow and optionally copy the badge into your README.
Each job reports the resolved HA version, imported modules and how to
reproduce the result locally. No vendor login is required.
[Setup and action pinning](docs/github-actions.md) · [Manual v0.5.0 setup](docs/developers.md#github-actions)

## Test several local checkouts

From this repository, list the integrations in your development folder,
choose the ones to test and check Docker before starting Home Assistant.

```sh
uv run --locked ha-smoketest discover ~/code
uv run --locked ha-smoketest discover ~/code --interactive
uv run --locked ha-smoketest doctor
uv run --locked ha-smoketest run --isolate --junit
```

The wizard creates a new `smoketest.yaml` and refuses to overwrite an
existing file. Press Enter for a credential-free platform check. Choose a
flow only for a trusted integration and enter environment variable **names**
only. Review the plan before running it. [Local setup guide](docs/local.md).

For quick checks, `check --clean-on-success` keeps a JSON summary only when
a check fails, skips or cannot finish. [JUnit and cleanup](docs/results.md#junit-and-cleanup).

## Start with your own integrations

To run scheduled checks, create a standalone project with one or more
public repositories. The runner discovers each domain from the latest
release. Supply `OWNER/REPO=DOMAIN` for offline generation.

```sh
ha-smoketest init andrewtryder/ha-eversource andrewtryder/ha-ebay
```

With Docker alone, run the following from a directory where you want
to create `ha-checks/`. This command needs no Docker socket mount.

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/out" \
  ghcr.io/andrewtryder/ha-smoketest:v0.5.0 init --output /out/ha-checks \
  andrewtryder/ha-eversource andrewtryder/ha-ebay
```

Review `ha-checks/checks.yaml` and choose where to run it.

| Where | Next step |
| --- | --- |
| CircleCI | Push the contents of `ha-checks` as a new repo. Connect it, then schedule `main` once a day. |
| Your server | `cd ha-checks && docker compose run --rm -T smoke` on a trusted Linux Docker host. |

The generated project checks platform imports without logins and writes JSON
and Prometheus reports. Docker runs require control of the Docker host.
[Set up your project, schedule and notifications](docs/standalone.md).

## Quick start

For hosted runs, [schedule CircleCI](#run-daily-on-circleci) without a home server.
For local runs, use a Linux host with Docker and internet access. Clone the repository
and choose **one** of these ways to run it.

```sh
git clone https://github.com/andrewtryder/ha-smoketest.git
cd ha-smoketest
```

### Docker Compose

With Compose v2, run the following on a trusted Docker host. The runner
requires access to the Docker socket, which gives it control of the host.

```sh
docker compose run --rm --build smoke
```

[Prebuilt Docker image](docs/docker.md#use-a-release-image) · [Self-hosting guide](docs/docker.md) · [Schedule with cron](docs/docker.md#schedule-on-a-server)

### Python CLI

Use uv in the **ha-smoketest checkout** for local development. It installs
the project into `.venv` in editable mode using the committed `uv.lock`.
Python 3.11+ is supported. Running Home Assistant also needs Docker.

```sh
uv sync --locked
uv run --locked ha-smoketest validate --config smoketest.example.yaml
uv run --locked ha-smoketest run --config smoketest.example.yaml
```

To test your own changes in a sibling repository, replace the final command
with `uv run --locked ha-smoketest check ../my-integration`. Add `--dry-run`
to verify discovery without Docker. For pip or pipx, see
[alternative installations](docs/developers.md#alternative-installations).

The starter checks USCCB readings and Eversource rates using public data.
It requires no vendor credentials. Open `smoketest-results/summary.json` for
the Home Assistant version, timings, entity counts and any failure details.

## Choose your coverage

| Configuration | Checks | Credentials |
| --- | --- | --- |
| [Starter](smoketest.example.yaml) | Two setup flows and entity checks | None |
| [Daily](examples/daily.yaml) | Two setup checks plus eight platform checks | None |
| [Collection](examples/collection.yaml) | Configure additional flows one at a time | Per integration |

**PASS** means the setup flow and entity checks passed. **PLATFORM_OK**
means the package, config flow (when present) and platform modules imported.
**IMPORTED** checks just the package. Only a flow checks live setup and data.

A healthy daily run reports `flow 2/2, platform 8/8, import 0/0`. No vendor
accounts are needed. [Add your own platform checks](docs/configuration.md#platform-checks).
[Understand the other results and exit codes](docs/results.md).

## Run daily on CircleCI

The steps below use **this repository’s example workflow**. For a project
created with `init`, follow [the standalone guide](docs/standalone.md#circleci).
CircleCI keeps the schedule and starts a fresh Ubuntu VM for each live test.
Your computer can be off. In CircleCI, schedule a daily pipeline on `main` with `run_live=true`,
`config_path=examples/daily.yaml` and `suite=daily`. Try the same profile locally
with `uv run --locked ha-smoketest run --config examples/daily.yaml`.

[Daily schedule parameters](docs/monitoring.md#daily-collection) · [Cron and GitHub Actions](docs/ci.md)

## Test your own integrations

Copy [the collection](examples/collection.yaml) to an untracked `smoketest.yaml`
and edit the repositories, domains and flow steps. Check for missing variable
names offline with the Python CLI or [mount individual files in Compose](docs/docker.md#private-configurations).

```sh
uv run --locked ha-smoketest validate
uv run --locked ha-smoketest check-env --include-disabled --env-root ~/code
```

By default, integrations share Home Assistant. Use `run --isolate` for a fresh
instance per integration. Use trusted code and separate jobs for sensitive
accounts. Setup can change vendor settings or sessions.
Read [how credentials and local paths work](docs/configuration.md) first.

## Optional monitoring

Use the local JSON report, write a Prometheus textfile, or export Influx line
protocol to your own publisher. The CLI sends no telemetry.
[Monitoring guide and Grafana queries](docs/monitoring.md).

## Support and license

Report [issues](https://github.com/andrewtryder/ha-smoketest/issues) with
the integration tag, Home Assistant version and sanitized failure reason.
See [Contributing](CONTRIBUTING.md), [Security](SECURITY.md) and the [MIT License](LICENSE).

Support development on [GitHub Sponsors](https://github.com/sponsors/andrewtryder)
or [Ko-fi](https://ko-fi.com/andrewtryder).
