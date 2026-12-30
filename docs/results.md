# Results and troubleshooting

The runner stages each selected release, starts HA on a random loopback port,
creates a temporary admin, drives the flows in order, and polls readiness.
One failed integration does not stop the others. A final container log scan
flags ERROR lines containing the component's Python logger (counts and logger
names only — raw log bodies are never printed). The CLI prints actionable,
sanitized diagnostics and atomically replaces `smoketest-results/summary.json`
relative to the config directory. It omits raw logs, credentials, tokens,
authentication responses, state values, and attributes.

## Standalone HTML reports

With v0.9.0, add `--html` to `check` or `run` to create `report.html`.
Open the file directly, even offline. It respects the browser's light or
dark setting. No scripts, telemetry, remote fonts or external assets are
required.

| Invocation | Output |
| --- | --- |
| `ha-smoketest check --html` | Single integration result in `smoketest-results/report.html` |
| `ha-smoketest check --matrix --html` | One comparison with details for each distinct image |
| `ha-smoketest check --ha stable --ha beta --html` | Independent reports under `stable/` and `beta/` |
| `ha-smoketest run --config checks.yaml --html` | Configured checks and entity counts in the plan's results directory |

A configured run can perform vendor logins. To review saved data without
starting any checks, render a schema 1.1 summary or version 1 matrix instead.

```sh
ha-smoketest report smoketest-results/summary.json
ha-smoketest report smoketest-results/matrix.json --results-dir review
```

The converter accepts a single JSON file up to 8 MiB and writes
`report.html` beside it by default. It replaces an existing report there.
An offline matrix shows the comparison only. Render individual target
summaries separately for details. The converter never follows target paths.

If entity counts disagree with the total, or a reused matrix result disagrees
with the original image's result, `report` exits with code 2 and leaves any
existing HTML file intact. An invalid entity count also stops `export` before
it writes any metrics. Check the original JSON before sharing the report.

The headline reflects the original exit status. Check individual rows for
skips and review any [baseline changes](regressions.md). Expected unknowns
remain in the raw entity counts. HTML shows domains, releases, versions,
durations, counts and fixed troubleshooting hints. It omits device and entity
identifiers, state values, raw diagnostics, credentials and logs. Review
integration names and versions before sharing.

Use `--junit` alongside `--html` for CI. A successful single check with
`--clean-on-success` retains explicit HTML output. A dry run creates
no reports. For upload instructions see [GitHub Actions](github-actions.md#download-an-html-report).

## Diagnostics examples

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

## Structured JSON report (`summary.json`)

Each run writes a versioned JSON report (`schema_version: "1.1"`) containing run
metadata, execution environment (`local`, `circleci`, `github_actions`, or an
explicit override), Home Assistant version, setup and total durations, failure
categories, entity counts, and required entity assertion results (with sanitized
state buckets only: `healthy`, `unknown`, `unavailable`, `empty`, or `missing`):

```json
{
  "schema_version": "1.1",
  "run_id": "550e8400-e29b-41d4-a716-446655440000",
  "started_at": "2026-12-25T18:00:00.000000Z",
  "finished_at": "2026-12-25T18:01:42.512000Z",
  "duration_seconds": 102.512,
  "environment": "local",
  "selection": "full",
  "coverage": {
    "flow": {"selected": 1, "passed": 1},
    "platform": {"selected": 0, "passed": 0},
    "import": {"selected": 0, "passed": 0}
  },
  "homeassistant_version": "2026.12.2",
  "phase": "complete",
  "status": "PASS",
  "exit_code": 0,
  "infrastructure_error": null,
  "results": [
    {
      "repo": "andrewtryder/ha-usccb-daily-readings",
      "domain": "usccb_daily_readings",
      "check_type": "flow",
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

Each row carries its intended `check_type` even on download failure.
Successful platform checks list the modules in `diagnostics.modules`. Coverage
counts all selected rows including skipped and unrun checks. Only observed
successes and failures count toward rates for each level.

## Regression checks and versions

The optional [regression workflow](regressions.md) compares existing reports
offline or checks the current run against a reviewed baseline. Schema 1.1
now also records the requested `homeassistant_target` and installed
`runner_version` alongside the resolved `homeassistant_version`. The package
version can be null in an uninstalled source tree.

When both numeric versions are known, Prometheus textfiles include
`ha_smoketest_build_info` with `runner_version` and `ha_version` labels.
Influx exports append a separate `ha_smoketest_build` line with these tags
and `observed_timestamp_seconds` equal to the batch completion time. Update
strict receivers before upgrading. Join on the completion time to exclude
old versions. Unresolved or mixed versions omit the series. Existing result
labels and per-integration metrics stay unchanged.

## Optional monitoring

See the [monitoring guide](monitoring.md) for cron, CircleCI, offline
Influx line protocol export, Grafana queries and a guide to writing your own
publisher. A run records `selection: full` for all enabled checks or
`selection: partial` with `--only`. Use `run --results-dir PATH` to isolate
each invocation. No metrics service or account is required.

## Prometheus textfiles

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
| `ha_smoketest_success` | Functional setup success, 1 for PASS or 0 for a failed flow check |
| `ha_smoketest_platform_success` | 1 for PLATFORM_OK or 0 for a failed platform check |
| `ha_smoketest_import_success` | 1 for IMPORTED or 0 for a failed package check |
| `ha_smoketest_run_<level>_selected` and `ha_smoketest_run_<level>_passed` | Counts for each level (flow, platform, import) |
| `ha_smoketest_result` | FAIL 0, PASS 1, SKIPPED 2, IMPORTED 3, NOT_RUN 4, PLATFORM_OK 5 |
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
   - Failed checks at any level use `ha_smoketest_result == 0`
   - Skipped integrations: `ha_smoketest_skipped == 1`
   - Stale passing runs (>8 days): `time() - ha_smoketest_last_success_timestamp_seconds > 691200`
   - Local vs CI comparison: group by `integration, environment`

## Exit codes and limits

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
tokens or verify long-term refresh behavior.
An entity with a value may still be stale. Use additional tests for data quality.

## JUnit and cleanup

```sh
ha-smoketest check --ha stable --ha beta --junit
ha-smoketest run --isolate --clean-on-success --junit
```

Both commands support `--junit`. Read `junit.xml` in the results directory
or, for multiple Home Assistant targets, in each tag subdirectory.
Each case identifies the domain, requested HA tag and check type. Failures
use fixed guidance. Skipped and unrun checks appear as skipped. Infrastructure
failures add a runner error. The CLI exit code still enforces the skip policy.
Invalid inputs and discovery errors can stop the command before reporting.

The public live CircleCI job stores the XML as test results. With the
updated reusable GitHub Action, `steps.smoke.outputs.junit` gives the path
alongside `steps.smoke.outputs.summary`. Use a step with `if: always()` to
collect available reports after a failed check.

By default the runner keeps JSON. With `--clean-on-success`, each fully
passing target skips writing a new `summary.json`. Explicit JUnit and
Prometheus files are retained. Failures and skips keep their JSON even
when skips are allowed. Previous files are never deleted by this option.
Choose a fresh results directory for each CI run and leave this flag off
if you use JSON for monitoring or export.

## Trust and cleanup

Custom integrations execute Python in the same HA process. They can access
each other's data and the network. Use only trusted code, pin reviewed tags,
and separate sensitive accounts into different runs. The harness invokes no
device actions, but setup code can have side effects. Keep personal config,
secrets and results out of Git. Never run a credentialed job on untrusted PRs.

The native runner mounts staged components and configuration read-only.
The [Compose runner](docker.md) copies them into an anonymous HA volume. The runner attempts cleanup after normal
exit, errors, Ctrl-C and SIGTERM. An abrupt host failure or SIGKILL can leave
a container or volume behind. Check `docker ps -a --filter name=ha-smoketest-`
before removing any stale test resources. Docker retains its image cache.
