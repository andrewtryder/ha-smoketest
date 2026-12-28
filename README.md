# ha-smoketest

<img src="docs/assets/icon.png" width="84" height="84" alt="ha-smoketest logo" align="right">

**Check your HACS integration in a fresh Home Assistant container.**
I built ha-smoketest to catch breakage across my integrations before users
have to report it. Each run starts Home Assistant, checks your code and
removes the container. Your home instance stays untouched.

[![Latest release](https://img.shields.io/github/v/release/andrewtryder/ha-smoketest?style=flat-square)](https://github.com/andrewtryder/ha-smoketest/releases/latest)
[![Validation on main](https://img.shields.io/github/actions/workflow/status/andrewtryder/ha-smoketest/test.yml?branch=main&style=flat-square&label=validation)](https://github.com/andrewtryder/ha-smoketest/actions/workflows/test.yml)
[![License](https://img.shields.io/github/license/andrewtryder/ha-smoketest?style=flat-square)](LICENSE)

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and start Docker.
Run these commands in a trusted checkout containing `custom_components/`.

```sh
uv tool install git+https://github.com/andrewtryder/ha-smoketest.git@v0.6.0
ha-smoketest check
```

**`PLATFORM_OK`** means the dependencies installed and the detected modules
imported. No vendor login is required. [Read the results](docs/results.md)
or [test setup and entities](docs/developers.md#go-beyond-imports).

## Check every pull request

```sh
ha-smoketest init --github-actions --repo OWNER/REPO
```

Replace `OWNER/REPO` with your GitHub repository. Commit the generated
workflow to check stable and beta on each PR. Copy the optional badge into
your README. [Workflow guide](docs/github-actions.md)

Keep HACS for distribution checks, Hassfest for integration metadata and
pytest for behavior. ha-smoketest adds a runtime check against Home Assistant.
[See what each tool catches](docs/developers.md#how-the-checks-work-together).

## More ways to run

- [Compare results against a baseline](docs/regressions.md)
- [Check several local integrations](docs/local.md)
- [Schedule daily checks on CircleCI or your own server](docs/standalone.md)
- [Use Docker Compose](docs/docker.md) or [connect monitoring](docs/monitoring.md)

[Documentation](https://andrewtryder.github.io/ha-smoketest/) · [Examples](examples/) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Sponsor](https://github.com/sponsors/andrewtryder) · [Ko-fi](https://ko-fi.com/andrewtryder)
