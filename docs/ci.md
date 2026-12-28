# CI and cron

For a project created with `ha-smoketest init`, follow the [standalone guide](standalone.md).
The examples below use a checkout of the runner repository. Run `uv sync --locked`
after checkout and after updates so cron can call the installed CLI directly.

For a containerized server, see the [daily Compose cron example](docker.md#schedule-on-a-server).

## Run every Sunday

For a checkout in `/opt/ha-smoketest`, add this line to the crontab of a user
who can run Docker. It runs at 06:00 in the host timezone. Linux `flock`
prevents concurrent runs. Adjust paths for your installation.

```cron
0 6 * * 0 cd /opt/ha-smoketest && /usr/bin/flock -n .run.lock .venv/bin/ha-smoketest run --config smoketest.yaml
```

No daemon or CI account is needed. Cron has its own environment. Use the
[per-integration files](configuration.md) or a private wrapper script outside this
repository. Never put passwords on the command line.

## GitHub Actions and CircleCI

To try the two public integrations from a hosted runner, choose **Actions →
Tests → Run workflow** on GitHub. Manual runs include the live examples.
Pushes and pull requests use only the bundled fixture and local tests.
The live examples can fail if a provider blocks the runner or the current
day’s feed has not yet been published.

For CircleCI, [`.circleci/config.yml`](https://github.com/andrewtryder/ha-smoketest/blob/main/.circleci/config.yml) runs unit tests
and tests the native and Compose runners on every push. The Docker tests use
the `machine` executor for a local daemon, bind mounts and loopback access. Live credential-free checks are
gated behind the `live-smoketest` workflow, which runs when `run_live=true`
(manual triggers via `circleci run trigger --branch main --param run_live=true`
or external schedules) or via `circleci preflight run`. Configure the target
file or integration with the `config_path` (default `smoketest.example.yaml`)
and optional `only` pipeline parameters. Under `reports/`, both `smoketest-summary.json` and
`smoketest-metrics.prom` are uploaded as artifacts even when a live smoke test
fails after writing them. Set `export_influx=true` for a third numeric artifact. Do not upload local vendor credentials to CircleCI for public checks.

### Daily CircleCI schedule

CircleCI stores the schedule in the project settings. Committing the YAML
alone leaves live checks off. Create one [schedule trigger](https://circleci.com/docs/guides/orchestrate/schedule-triggers/)
for `main`, select all seven days and choose one run per day at a UTC hour.
Set `run_live=true`, `config_path=examples/daily.yaml` and `suite=daily`.
Check the first scheduled pipeline for the `live-smoketest` workflow and
the artifacts under `reports/`. Enable failed build notifications for alerts.

CircleCI supplies a fresh Ubuntu VM with Docker for the live job. The CLI
starts Home Assistant there, so the providers see a cloud IP. A local cron
job uses your own server and its network. Use [the same plan](monitoring.md#daily-collection)
to compare results if a provider rejects cloud traffic.
