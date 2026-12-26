# ha-smoketest

<img src="docs/assets/icon.png" width="112" height="112" alt="ha-smoketest logo">

Run Home Assistant custom integrations in one disposable Docker container. Get a
pass/fail summary, then remove the container and its data. Run it from a terminal
or cron on a machine with a local Docker engine.

[![Latest release](https://img.shields.io/github/v/release/andrewtryder/ha-smoketest?style=flat-square)](https://github.com/andrewtryder/ha-smoketest/releases/latest)
[![Validation on main](https://img.shields.io/github/actions/workflow/status/andrewtryder/ha-smoketest/test.yml?branch=main&style=flat-square&label=validation)](https://github.com/andrewtryder/ha-smoketest/actions/workflows/test.yml)
[![License](https://img.shields.io/github/license/andrewtryder/ha-smoketest?style=flat-square)](LICENSE)

## What can I do with it?

- Check a collection of integrations from GitHub releases or local checkouts.
- Exercise config flows, verify entities and catch logged errors on a schedule.
- Keep results local or [export numeric metrics](docs/monitoring.md) for a dashboard.

**Early development.** Start with the two public examples. They fetch USCCB
readings and Eversource rates without vendor credentials. A live test depends
on those services being reachable from your network.

## Requirements and compatibility

You need Python 3.11 or newer, a local Docker engine with the Docker CLI on
your PATH, and internet access. These commands assume a Linux shell.

## Quick start

```sh
git clone https://github.com/andrewtryder/ha-smoketest.git
cd ha-smoketest
python3 -m venv .venv
.venv/bin/python -m pip install .
cp smoketest.example.yaml smoketest.yaml
.venv/bin/ha-smoketest validate
.venv/bin/ha-smoketest run
```

Validation checks the YAML structure offline. To test just one enabled repository,
use `ha-smoketest run --only andrewtryder/ha-eversource` from the activated environment.

## Run daily on CircleCI

[The daily example](examples/daily.yaml) checks all ten repositories without
a vendor login. USCCB and Eversource run through setup and entity checks.
The other eight install and import their modules. **IMPORTED** tells you the
module loaded. Login and data checks still need a separate configured run.

For a daily schedule on main, set `run_live=true`,
`config_path=examples/daily.yaml` and `suite=daily`. Add `export_influx=true`
only if you want a numeric artifact. [Setup and monitoring](docs/monitoring.md#daily-collection)
covers scheduling, credentials and how to adapt the list.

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

## Use existing local checkouts and .env files

Use one directory for your checkouts. The [collection](examples/collection.yaml)
sets `runner.env_root: ~/code`. For `owner/example`, this looks up
`~/code/example/.env` only when the entry needs a variable. It never searches
unlisted repositories or combines the files. Review your config before using it.
To check the collection directly, without changing your private configuration:

```sh
.venv/bin/ha-smoketest check-env --config examples/collection.yaml --include-disabled --env-root ~/code
```

To use your own repos, copy the collection if you do not already have a config.
Edit the repository keys, domains, steps and `${NAME}` placeholders to match your
integrations. The following commands preserve an existing config.

```sh
test -e smoketest.yaml || cp examples/collection.yaml smoketest.yaml
.venv/bin/ha-smoketest validate
.venv/bin/ha-smoketest check-env --include-disabled
```

The offline check reports missing **names** and exits 1 for missing required
values. Conditional fields are informational. It makes no network requests,
starts no containers and does not authenticate with vendors. By default it
checks only enabled entries. Use `--only owner/repo` to narrow it down.
`--include-disabled` applies only to this offline check.

The small starter config has no automatic file lookup. To enable the same
behavior for any collection, add this setting to the existing `runner` block.

```yaml
runner:
  env_root: ~/code
```

The command-line `--env-root` overrides this directory for one invocation.
An explicit `env_file` on an integration overrides either root. Paths in YAML
are relative to the config, while CLI paths are relative to the current
directory. Both support `~`. Automatic lookup rejects symlinks and ambiguous
repository names. If you have two owners with the same repository name,
assign explicit paths. For example, a private config can include this entry
under `integrations`.

```yaml
  owner/example:
    domain: example
    env_file: ../example/.env
    local_path: ../example
    flow_steps:
      - step: user
        username: ${LOGIN_EMAIL}
        password: ${LOGIN_PASSWORD}
```

- Omit `local_path` to keep testing GitHub releases using local credentials.
  With it, the runner snapshots `custom_components/<domain>` under that
  checkout, including uncommitted changes. Remove any explicit release
  `version` for this entry. Symlinks are rejected, and dotfiles, bytecode,
  the configured env file and standard HA secrets files are excluded. Keep
  other private files outside the component directory.
- Use `env_file: false` for exported variables only, or `env_file: .env` for
  a file beside the config. Match placeholders to existing variable names.
  Exported variables take precedence, even when empty. Missing required
  values are reported by name. An offline check cannot tell whether the
  vendor will accept a login.
- The runner parses dotenv files without shell execution or variable
  interpolation. It does not export the parsed values. Only requested fields
  are sent to the disposable HA instance. All installed integrations share
  that instance. For sensitive accounts, run one trusted integration at a
  time with `--only`.
- Keep `smoketest.yaml` and dotenv files untracked. Check the ignore rules in
  every sibling repository. Do not upload credentials, raw logs, or HA
  storage to CI. The public sample workflow needs no vendor credentials.

## Configure a test

Edit the `integrations` mapping in your local YAML. Use a public GitHub
repository with a release tag containing `custom_components/<domain>/`.
For example, to check a form followed by an optional account selection, use
a block like this with your own repository, domain, field names and entity ID.

```yaml
version: 1
integrations:
  owner/example:
    domain: example
    version: v1.2.3
    flow_steps:
      - step: user
        username: ${EXAMPLE_USERNAME}
        password: ${EXAMPLE_PASSWORD}
      - step: account
        optional: true
        account_id: ${EXAMPLE_ACCOUNT}
    expect:
      min_entities: 2
      entity_ids: [sensor.example_level]
```

- Omit the integration version to use the latest GitHub release. Set
  `homeassistant.version` to an image tag to override `stable`.
- Set `enabled: false` to exclude an entry entirely. A plan with no enabled
  entries is rejected. Each selected domain must be unique.
- Form fields are submitted as typed YAML scalars. An entire value written
  as `${NAME}` is read from the environment as a string when HA requests
  the step. For a menu use `{step: user, menu: option_name}`.
- The default `setup: flow` requires a loaded config entry and at least one
  enabled entity with a usable state. All listed entity IDs must also have
  values. Both checks use the entry's own entity registry records.
- `setup: install_only` imports the Python module in a separate process in
  the container. It reports **IMPORTED**. This skips setup and data checks,
  and skips dependency installation by default. Set `install_requirements: true`
  on an install-only entry to have HA install its manifest requirements
  before import. Only enable this for trusted integrations and dependencies.
- The default startup and per-integration timeouts are 180 seconds each.
  See [the starter config](smoketest.example.yaml) for the settings.

[The larger example](examples/collection.yaml) covers ten repositories.
Eight are disabled by default. Review account behavior before enabling them.
Use separate test accounts where possible. Never poll an EcoWater account
alongside an existing instance. VoIP.ms must have automatic webhook management
disabled. Xfinity's Browserless flow sends credentials to an external service
and may incur charges. eBay is import-only.

## Results, diagnostics, and limits

The runner stages each selected release, starts HA on a random loopback port,
creates a temporary admin, drives the flows in order, and polls readiness.
One failed integration does not stop the others. A final container log scan
flags ERROR lines containing the component's Python logger (counts and logger
names only — raw log bodies are never printed). The CLI prints actionable,
sanitized diagnostics and atomically replaces `smoketest-results/summary.json`
relative to the config directory. It omits raw logs, credentials, tokens,
authentication responses, state values, and attributes.

### Diagnostics examples

Passing integrations print one line with healthy/total entity counts. Failures
print a structured block identifying the failure category, timeout, config entry
state, entity counts, failing required entities, or logger names:

```text
usccb_daily_readings v0.2.0 FAIL
  Failure: Entity readiness timeout
  Timeout: 180 seconds
  Config entry: loaded
  Healthy entities: 4/6
  Required entity: sensor.usccb_daily_readings_gospel
  State: unknown

example_retry v1.0.0 FAIL
  Failure: Config entry setup timeout
  Timeout: 180 seconds
  Config entry: setup_retry
  Details: Config entry stuck retrying setup (setup_retry) after 180 seconds

example_auth v1.2.0 FAIL
  Failure: Authentication failed
  Config entry: -
  Details: Authentication failed (invalid_auth)
```

Entry setup timeouts (`config_entry_setup_timeout`) are reported separately from
entity readiness timeouts (`entity_readiness_timeout`) so you can immediately
tell whether setup failed to load or loaded with unhealthy/unknown entities.
Other failure categories include `download_failure`, `import_failure`,
`ha_startup_failure`, `auth_failure`, `unexpected_step`, `config_flow_failure`,
`config_entry_setup_failure`, `log_error`, and `api_error`.

### Structured JSON report (`summary.json`)

Each run writes a versioned JSON report (`schema_version: "1.0"`) containing run
metadata, execution environment (`local`, `circleci`, `github_actions`, or an
explicit override), Home Assistant version, setup and total durations, failure
categories, entity counts, and required entity assertion results (with sanitized
state buckets only: `healthy`, `unknown`, `unavailable`, `empty`, or `missing`):

```json
{
  "schema_version": "1.0",
  "run_id": "550e8400-e29b-41d4-a716-446655440000",
  "started_at": "2026-12-25T18:00:00.000000Z",
  "finished_at": "2026-12-25T18:01:42.512000Z",
  "duration_seconds": 102.512,
  "environment": "local",
  "homeassistant_version": "2026.12.2",
  "phase": "complete",
  "status": "PASS",
  "exit_code": 0,
  "infrastructure_error": null,
  "results": [
    {
      "repo": "andrewtryder/ha-usccb-daily-readings",
      "domain": "usccb_daily_readings",
      "release": "v0.2.1",
      "status": "PASS",
      "failure_category": null,
      "reason": "",
      "setup_duration_seconds": 3.412,
      "duration_seconds": 5.841,
      "config_entry_state": "loaded",
      "entities": {
        "total": 6,
        "healthy": 6,
        "unknown": 0,
        "unavailable": 0
      },
      "required_entities": [
        {
          "entity_id": "sensor.usccb_daily_readings_gospel",
          "state": "healthy",
          "passed": true
        }
      ],
      "diagnostics": {
        "entities_checked": true
      }
    }
  ]
}
```

### Optional monitoring

See the [monitoring guide](docs/monitoring.md) for cron, CircleCI, offline
Influx line protocol export, Grafana queries and a guide to writing your own
publisher. A run records `selection: full` for all enabled checks or
`selection: partial` with `--only`. Use `run --results-dir PATH` to isolate
each invocation. No metrics service or account is required.

### Prometheus textfiles

No monitoring stack is required. When you want to feed results into Prometheus
and Grafana (for example via `node_exporter`'s textfile collector), opt in by
passing `--prometheus-file PATH` to `ha-smoketest run` or setting
`runner.prometheus_file` in your config:

```yaml
runner:
  prometheus_file: /var/lib/node_exporter/textfile_collector/ha_smoketest.prom
  environment: local  # optional; auto-detects local, circleci, github_actions
```

You can also override the environment label per invocation with
`--environment NAME`.

Metrics are written atomically (`0644` permissions) using only stable,
low-cardinality labels (`integration` and `environment`). Credentials, entity
IDs, run IDs, timestamps, and error text are never used as metric labels.

| Metric | Meaning |
| --- | --- |
| `ha_smoketest_success` | `1` for `PASS`, `0` for `FAIL`, omitted for all other outcomes |
| `ha_smoketest_result` | FAIL 0, PASS 1, SKIPPED 2, IMPORTED 3, NOT_RUN 4 |
| `ha_smoketest_run_exit_code` | 0, 1 or 2 as described below |
| `ha_smoketest_entities_unknown` | Enabled entities in the `unknown` state |
| `ha_smoketest_skipped` | `1` for `SKIPPED`, `0` otherwise (distinguishes skips from failures and missing tests) |
| `ha_smoketest_duration_seconds` | Total integration test duration |
| `ha_smoketest_setup_duration_seconds` | Config flow start until entry `loaded` |
| `ha_smoketest_entities_total` | Enabled entities registered for the integration |
| `ha_smoketest_entities_healthy` | Enabled entities in a healthy state |
| `ha_smoketest_entities_unavailable` | Enabled entities in the `unavailable` state |
| `ha_smoketest_last_run_timestamp_seconds` | Unix epoch of the latest PASS or FAIL |
| `ha_smoketest_last_success_timestamp_seconds` | Unix epoch of the latest passing run (preserved from the prior metrics file on failure/skip) |
| `ha_smoketest_run_duration_seconds` | Total run duration (`environment` label only) |

Example output:

```text
# HELP ha_smoketest_success Whether the integration smoke test passed (1=pass, 0=fail; omitted for other outcomes).
# TYPE ha_smoketest_success gauge
ha_smoketest_success{integration="eversource_rates",environment="local"} 1
ha_smoketest_success{integration="usccb_daily_readings",environment="local"} 1

# HELP ha_smoketest_skipped Whether the integration smoke test was skipped (1=skipped, 0=otherwise).
# TYPE ha_smoketest_skipped gauge
ha_smoketest_skipped{integration="eversource_rates",environment="local"} 0
ha_smoketest_skipped{integration="usccb_daily_readings",environment="local"} 0

# HELP ha_smoketest_duration_seconds Total duration of the integration smoke test in seconds.
# TYPE ha_smoketest_duration_seconds gauge
ha_smoketest_duration_seconds{integration="eversource_rates",environment="local"} 6.12
ha_smoketest_duration_seconds{integration="usccb_daily_readings",environment="local"} 4.85

# HELP ha_smoketest_run_duration_seconds Total execution duration of the ha-smoketest run in seconds.
# TYPE ha_smoketest_run_duration_seconds gauge
ha_smoketest_run_duration_seconds{environment="local"} 92.4
```

To display results in Grafana later:

1. Point `node_exporter --collector.textfile.directory` at the folder holding
   `ha_smoketest.prom` (or scrape an exporter reading the file).
2. Scrape `node_exporter` with Prometheus (no Grafana/Prometheus plugin is
   needed inside `ha-smoketest`).
3. Build panels or alerts with PromQL such as:
   - Failing integrations: `ha_smoketest_success == 0`
   - Skipped integrations: `ha_smoketest_skipped == 1`
   - Stale passing runs (>8 days): `time() - ha_smoketest_last_success_timestamp_seconds > 691200`
   - Local vs CI comparison: group by `integration, environment`

| Exit | Meaning |
| --- | --- |
| 0 | All requested checks passed, subject to the skip policy |
| 1 | A check failed or required input was missing |
| 2 | Invalid configuration, infrastructure failure or report write failure |

A missing variable reports **SKIPPED**. Set `runner.fail_on_skipped: false`
to allow skips. Reports from older runs may remain if validation or writing
fails. Check the exit code.

This tests fresh installation from GitHub tag archives or local snapshots. It does not install
the HACS UI, run Supervisor apps, follow interactive OAuth redirects, seed
tokens, discover repositories, or verify long-term refresh behavior.
An entity with a value may still be stale. Use additional tests for data quality.

## Trust and cleanup

Custom integrations execute Python in the same HA process. They can access
each other's data and the network. Use only trusted code, pin reviewed tags,
and separate sensitive accounts into different runs. The harness invokes no
device actions, but setup code can have side effects. Keep personal config,
secrets and results out of Git. Never run a credentialed job on untrusted PRs.

The container uses an anonymous config volume and read-only mounts for the
staged components and configuration. The runner attempts cleanup after normal
exit, errors, Ctrl-C and SIGTERM. An abrupt host failure or SIGKILL can leave
a container or volume behind. Check `docker ps -a --filter name=ha-smoketest-`
before removing any stale test resources. Docker retains its image cache.

## Development

```sh
.venv/bin/python -m unittest discover -s tests -v
TEST_DOCKER=1 .venv/bin/python -m unittest discover -s tests -p test_docker.py -v
```

The first command uses synthetic credentials and local HTTP and WebSocket
servers. The second pulls the official HA image and loads a bundled fixture
without contacting a vendor account.

To try the two public integrations from a hosted runner, choose **Actions →
Tests → Run workflow** on GitHub. Manual runs include the live examples.
Pushes and pull requests use only the bundled fixture and local tests.
The live examples can fail if a provider blocks the runner or the current
day’s feed has not yet been published.

For CircleCI, [`.circleci/config.yml`](.circleci/config.yml) runs unit tests
and the Docker fixture on every push using the `machine` executor (required
for bind mounts and loopback port access). Live credential-free checks are
gated behind the `live-smoketest` workflow, which runs when `run_live=true`
(manual triggers via `circleci run trigger --branch main --param run_live=true`
or external schedules) or via `circleci preflight run`. Configure the target
file or integration with the `config_path` (default `smoketest.example.yaml`)
and optional `only` pipeline parameters. Under `reports/`, both `smoketest-summary.json` and
`smoketest-metrics.prom` are uploaded as artifacts even when a live smoke test
fails after writing them. Set `export_influx=true` for a third numeric artifact. Do not upload local vendor credentials to CircleCI for public checks.

Please include the HA version, integration
tag and sanitized failure reason in bug reports.

## More documentation

- [Optional monitoring and publishing](docs/monitoring.md)
- [Contributing, Conventional Commits and releases](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Release history](https://github.com/andrewtryder/ha-smoketest/releases)

## Support and license

Open a [GitHub issue](https://github.com/andrewtryder/ha-smoketest/issues) for
reproducible problems. This independent community tool uses the [MIT License](LICENSE).

You can support development on [GitHub Sponsors](https://github.com/sponsors/andrewtryder)
or [Ko-fi](https://ko-fi.com/andrewtryder).
