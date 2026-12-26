# Home Assistant integration checks

Review `checks.yaml` and the pinned runner in `compose.yaml`. Use only
trusted releases. The runner controls the Docker host through its socket.
Home Assistant runs third-party integration code and dependencies.

## Choose one scheduler

- **CircleCI** — Commit this folder as a new repository with the files at
  its root. Connect it to CircleCI. Run a pipeline on `main` once with
  `run_smoke=true`, then create one daily schedule on `main` with default
  parameters. Ordinary pushes do not run smoke tests. Look under the job's
  **Artifacts → reports** and enable failed-build notifications.
- **Your Linux server** — Install Docker Engine and Compose v2. Run
  `docker compose run --rm -T smoke validate`, then
  `docker compose run --rm -T smoke`. Open `results/summary.json`.
  A daily cron entry for a checkout in /opt/ha-checks follows. Change the
  path and local hour to suit your server. Retain or prune dated reports.

```cron
0 8 * * * cd /opt/ha-checks && SMOKE_RESULTS="./results/$(date +\%s)" /usr/bin/flock -n .run.lock docker compose run --rm -T smoke
```

The plan imports platform modules without a login. PLATFORM_OK does not
verify account access or entity data. To catch a platform being removed,
add an explicit list such as `modules: [config_flow, sensor]` to its entry.
Pin a tag with `version: v1.2.3` or omit it to track the latest release.
Commit the public plan only. Keep secrets and sensitive reports private.
Each run writes JSON and Prometheus results. No monitoring service is required.

[Configuration](https://github.com/andrewtryder/ha-smoketest/blob/@RELEASE@/docs/configuration.md) ·
[Monitoring](https://github.com/andrewtryder/ha-smoketest/blob/@RELEASE@/docs/monitoring.md)
