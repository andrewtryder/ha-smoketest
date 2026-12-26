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

## What can I do with it?

- Check a new Home Assistant release against several custom integrations.
- Test a local checkout before publishing a release.
- Schedule daily checks and optionally send numeric results to a dashboard.

## Start with your own integrations

From v0.3.0, you can create a standalone project without forking this repo.
Use the GitHub repository and the `domain` from each integration’s
`custom_components/<domain>/manifest.json`. Replace these examples with yours.

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/out" \
  ghcr.io/andrewtryder/ha-smoketest:v0.3.0 init --output /out/ha-checks \
  andrewtryder/ha-eversource=eversource_rates andrewtryder/ha-ebay=ebay
```

Generation is offline once you have the image. Review `ha-checks/checks.yaml`
and choose where to run it.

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

With Python 3.11+ and the Docker CLI on your PATH, run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/ha-smoketest run --config smoketest.example.yaml
```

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
with `.venv/bin/ha-smoketest run --config examples/daily.yaml`.

[Daily schedule parameters](docs/monitoring.md#daily-collection) · [Cron and GitHub Actions](docs/ci.md)

## Test your own integrations

Copy [the collection](examples/collection.yaml) to an untracked `smoketest.yaml`
and edit the repositories, domains and flow steps. Check for missing variable
names offline with the Python CLI or [mount individual files in Compose](docs/docker.md#private-configurations).

```sh
.venv/bin/ha-smoketest validate
.venv/bin/ha-smoketest check-env --include-disabled --env-root ~/code
```

All integrations in one run share Home Assistant. Use trusted code and separate
runs for sensitive accounts. Setup can change vendor settings or sessions.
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
