# Monitor your own integrations

Use this guide if you maintain custom integrations and want a daily check
without maintaining a fork. Your project contains a test plan and the files
to run it. Choose **one** scheduler. No Grafana account, publishing service
or permanent Home Assistant instance is required.

## Create a project

Run `ha-smoketest init OWNER/REPO` to inspect the latest public GitHub release
and discover its domain. This downloads the source archive without importing
the integration. The plan will follow future releases. Use `OWNER/REPO@TAG`
to inspect and pin a specific tag. For a repository with several components,
or for offline generation, specify `OWNER/REPO=DOMAIN` or `OWNER/REPO=DOMAIN@TAG`.
Find the domain under `custom_components/<domain>/manifest.json`.
The integration must have a public GitHub release, or a tag when pinned.

With the installed Python CLI, run

```sh
ha-smoketest init --output ha-checks \
  andrewtryder/ha-eversource=eversource_rates \
  andrewtryder/ha-ebay=ebay@v2.0.0
```

Or generate a project with Docker from a directory where you can create
`ha-checks/`.

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/out" \
  ghcr.io/andrewtryder/ha-smoketest:v0.6.0 init --output /out/ha-checks \
  andrewtryder/ha-eversource andrewtryder/ha-ebay
```

The Docker example uses online discovery. Explicit domains skip those requests.
No Docker socket, GitHub token or vendor account is needed for generation.
The output directory must be new. To add a check later, edit `checks.yaml`.
With explicit domains, the first run verifies that the tag and component exist.

| File | Purpose |
| --- | --- |
| `checks.yaml` | Your repositories, domains, check types and Home Assistant version |
| `compose.yaml` | Pinned runner shared by the server and CircleCI |
| `.circleci/config.yml` | Hosted job and report artifacts |
| `.gitignore` | Keeps local reports, lock and common credential files untracked |
| `README.md` | Commands and scheduling instructions for your team |

The runner controls Docker through its socket. Use a trusted machine and
review releases, dependencies and the image before running. Keep vendor
credentials outside this project. Importing third-party code can have side
effects even when no login flow is submitted.

## CircleCI

1. Put the generated files at the root of a new repository on `main`.
   Include the hidden `.circleci` directory. Connect this project to CircleCI.
   No project variables or contexts are needed.
2. Run a pipeline on `main` with boolean parameter `run_smoke=true` to
   check the setup once. The default for pushes is false. Check the
   `smoke-tests` workflow, the job exit status and **Artifacts → reports**.
3. Create one [schedule trigger](https://circleci.com/docs/guides/orchestrate/schedule-triggers/)
   on `main` for all seven days, once per day. For example, select the
   13 UTC hour or enter `0 13 * * *` where cron is available. Leave
   parameters at their defaults. The schedule event selects the job.
4. Enable failed-build notifications. Monitor the time of the most recent
   report separately if you need to detect a missed schedule.

The hosted job runs Compose on an ephemeral Ubuntu machine. No home server
needs to stay online. The generated workflow has its own parameters. The
runner repository’s `run_live` and `config_path` parameters do not apply.

## Linux server

From the generated directory, use Docker Engine with Compose v2.

```sh
docker compose run --rm -T smoke validate
docker compose run --rm -T smoke
cat results/summary.json
```

The job exits when it finishes. Use the cron line in the generated README
for daily runs with overlap protection and dated reports. Set a retention
policy for the reports. The generated configuration does not send metrics.
See [monitoring](monitoring.md) to consume `metrics.prom` or the JSON report.

## Improve a check before users see a regression

The default `platform` check imports detected modules against stable HA.
Add expected modules to catch a platform disappearing in a release.
For a public data source, a `flow` check can also verify setup and live
entities. Replace the corresponding entries under `integrations` with these
examples to see the difference.

```yaml
  andrewtryder/ha-ebay:
    domain: ebay
    setup: platform
    modules: [config_flow, sensor, calendar]
  andrewtryder/ha-eversource:
    domain: eversource_rates
    setup: flow
    flow_steps:
      - step: user
        territory: nh
      - step: rate_class
        rate_class: r
    expect:
      min_entities: 3
```

If one breaks, inspect the [report](results.md) for the failure category,
integration release and HA version. Reproduce with that release pinned,
then compare the previous integration tag on the same HA version. To test
an unpublished fix, remove its tag, set `local_path: /checkout` on just that
entry in a private copy and mount your working tree read-only.

```sh
docker compose run --rm -T -v "$HOME/code/ha-eversource:/checkout:ro" \
  smoke run --only andrewtryder/ha-eversource --results-dir /results/candidate
```

A platform pass says nothing about authentication. Add [account checks](configuration.md)
separately after reviewing side effects, API quotas, IP restrictions and
session behavior. Use an isolated run per sensitive account. Do not add
credentials to public CI or commit a private configuration.
