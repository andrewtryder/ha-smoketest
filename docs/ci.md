# CI and cron

## Run every Sunday

For a checkout in `/opt/ha-smoketest`, add this line to the crontab of a user
who can run Docker. It runs at 06:00 in the host timezone. Linux `flock`
prevents concurrent runs. Adjust paths for your installation.

```cron
0 6 * * 0 cd /opt/ha-smoketest && /usr/bin/flock -n .run.lock .venv/bin/ha-smoketest run --config smoketest.yaml
```

No daemon or CI account is needed. Cron has its own environment. Use the
per-integration files below or a private wrapper script outside this
repository. Never put passwords on the command line.

## GitHub Actions and CircleCI

To try the two public integrations from a hosted runner, choose **Actions →
Tests → Run workflow** on GitHub. Manual runs include the live examples.
Pushes and pull requests use only the bundled fixture and local tests.
The live examples can fail if a provider blocks the runner or the current
day’s feed has not yet been published.

For CircleCI, [`.circleci/config.yml`](../.circleci/config.yml) runs unit tests
and the Docker fixture on every push using the `machine` executor (required
for bind mounts and loopback port access). Live credential-free checks are
gated behind the `live-smoketest` workflow, which runs when `run_live=true`
(manual triggers via `circleci run trigger --branch main --param run_live=true`
or external schedules) or via `circleci preflight run`. Configure the target
file or integration with the `config_path` (default `smoketest.example.yaml`)
and optional `only` pipeline parameters. Under `reports/`, both `smoketest-summary.json` and
`smoketest-metrics.prom` are uploaded as artifacts even when a live smoke test
fails after writing them. Set `export_influx=true` for a third numeric artifact. Do not upload local vendor credentials to CircleCI for public checks.

For a ten-integration schedule see [Daily collection](monitoring.md#daily-collection).
