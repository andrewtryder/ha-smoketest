# ha-smoketest documentation

<img src="assets/icon.png" width="96" height="96" alt="ha-smoketest">

Test Home Assistant custom integrations from a terminal, cron or CI.
Start with the [quick start](../README.md#quick-start) and choose a guide.

| I want to… | Start here |
| --- | --- |
| Check a HACS checkout or add a GitHub Action | [Developer quick start](developers.md) |
| Discover local checkouts and check Docker | [Local setup wizard and doctor](local.md) |
| Create my own CircleCI or Compose project | [Standalone setup](standalone.md) |
| Run on a Docker server without installing Python | [Docker Compose](docker.md) |
| Test my own releases or local changes | [Configuration, setup steps and .env files](configuration.md) |
| Understand a failed check | [Results, exit codes and cleanup](results.md) |
| Set up a recurring run | [CI and cron](ci.md) |
| Run ten integrations without a vendor account | [Daily collection](monitoring.md#daily-collection) |
| Build a dashboard | [Prometheus and Influx export](monitoring.md) |
| Submit a change | [Tests and release process](../CONTRIBUTING.md) |

## Example configurations

- [Starter](../smoketest.example.yaml) runs two public setup flows.
- [Daily](../examples/daily.yaml) adds eight platform checks.
- [Collection](../examples/collection.yaml) shows how to configure optional authenticated flows.

Review [security guidance](../SECURITY.md) before using real accounts.
