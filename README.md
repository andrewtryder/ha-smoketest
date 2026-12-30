# ha-smoketest

<img src="https://raw.githubusercontent.com/andrewtryder/ha-smoketest/main/docs/assets/icon.png" width="84" height="84" alt="ha-smoketest logo" align="right">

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
uv tool install git+https://github.com/andrewtryder/ha-smoketest.git@v0.7.0
ha-smoketest check
```

Once v0.8.0 is published on PyPI, use `uvx ha-smoketest check` for a
one-off check. Add `--matrix` to compare stable, beta and the previous
Home Assistant release month in a single run.
[Matrix guide](https://andrewtryder.github.io/ha-smoketest/developers.html#compatibility-matrix)

**`PLATFORM_OK`** means the dependencies installed and the detected modules
imported. No vendor login is required. [Read the results](https://andrewtryder.github.io/ha-smoketest/results.html)
or [test setup and entities](https://andrewtryder.github.io/ha-smoketest/developers.html#go-beyond-imports).

## Check every pull request

```sh
ha-smoketest init --github-actions --repo OWNER/REPO
```

Replace `OWNER/REPO` with your GitHub repository. Commit the generated
workflow to check stable and beta on each PR. Copy the optional badge into
your README. [Workflow guide](https://andrewtryder.github.io/ha-smoketest/github-actions.html)

Keep HACS for distribution checks, Hassfest for integration metadata and
pytest for behavior. ha-smoketest adds a runtime check against Home Assistant.
[See what each tool catches](https://andrewtryder.github.io/ha-smoketest/developers.html#how-the-checks-work-together).

## More ways to run

- [Compare results against a baseline](https://andrewtryder.github.io/ha-smoketest/regressions.html)
- [Check several local integrations](https://andrewtryder.github.io/ha-smoketest/local.html)
- [Schedule daily checks on CircleCI or your own server](https://andrewtryder.github.io/ha-smoketest/standalone.html)
- [Use Docker Compose](https://andrewtryder.github.io/ha-smoketest/docker.html) or [connect monitoring](https://andrewtryder.github.io/ha-smoketest/monitoring.html)

[Documentation](https://andrewtryder.github.io/ha-smoketest/) · [Examples](https://github.com/andrewtryder/ha-smoketest/tree/main/examples/) · [Contributing](https://github.com/andrewtryder/ha-smoketest/blob/main/CONTRIBUTING.md) · [Security](https://github.com/andrewtryder/ha-smoketest/blob/main/SECURITY.md) · [Sponsor](https://github.com/sponsors/andrewtryder) · [Ko-fi](https://ko-fi.com/andrewtryder)
