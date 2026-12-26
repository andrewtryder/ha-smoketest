# Optional monitoring

The CLI runs without telemetry. A completed run writes a versioned JSON file.
Choose one of these paths. Neither makes an outbound metrics request.

| Where you run | Output | How to use it |
| --- | --- | --- |
| Persistent host | `run --prometheus-file /path/ha.prom` | Scrape node_exporter's textfile collector. Use a distinct file and environment for each suite. |
| Cron or ephemeral CI | `export --input PATH --format influx` | Pass the numeric batch to your own trusted publisher. |
| Custom backend | `summary.json` | Read only the fields your adapter needs. Keep diagnostics private. |

## Capture one execution

Use an empty directory per invocation so a failed preflight cannot resend a
previous success. This POSIX shell example is safe to try locally. It prints
the batch. Replace that step with a handoff to your publisher if desired.

```sh
set -eu
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
rc=0
ha-smoketest run --config smoketest.example.yaml --results-dir "$dir" || rc=$?
if [ -s "$dir/summary.json" ]; then
  if ha-smoketest export --input "$dir/summary.json" --format influx \
      --runner local --environment test --suite manual --max-age-seconds 900 \
      > "$dir/metrics.influx"; then
    cat "$dir/metrics.influx"
  else
    echo "Metrics export failed" >&2
  fi
else
  echo "No current summary available" >&2
fi
exit "$rc"
```

Save as a script with the virtual environment on PATH for cron. Keep failed
runs in the feed. Capture delivery errors separately so an outage cannot turn
a failing check green. If the process dies before a report is written, use a
missing-report alert. Export returns 2 on invalid input with no partial batch.

## Data contract

The exporter reads schemas 1.0 and 1.1 without loading config, Docker or .env files.
It emits one `ha_smoketest_run` point and one `ha_smoketest` point per domain.
All points use the same completion timestamp in Unix nanoseconds. Send the
batch unchanged to an Influx-compatible endpoint accepting ns timestamps.

- Tags are `--app` (ha-smoketest), `--environment` (test), `--runner` (the
  report's environment by default) and `--suite` (manual). Use 1–32 lowercase
  letters, digits, underscores or hyphens. Keep these choices stable.
- `scope` is full, partial for `--only`, or unknown for legacy reports.
  Full means all enabled checks in that configuration. Use different suite
  names for different configurations. An integration point also has an
  `integration` tag containing the validated domain (up to 64 characters).
- The run fields are `exit_code`, `duration_seconds` and
  `completed_timestamp_seconds`. Exit 2 indicates a runner problem.
- Integration fields include `result`, measured durations (`duration_seconds`
  and `setup_duration_seconds`) and observed `entities_total`, `entities_healthy`,
  `entities_unknown`, `entities_unavailable`. An absent field means unmeasured.
  The export excludes release names, run IDs, error messages and entity IDs.

In schema 1.1, run fields also include `flow_selected`, `flow_passed`,
`platform_selected`, `platform_passed`, `import_selected` and `import_passed`.
A full run covers all configured entries, which may include module checks.

| Check level | Successful result | Per-check field |
| --- | --- | --- |
| Flow and entities | PASS (1) | `success` |
| Package and platforms | PLATFORM_OK (5) | `platform_success` |
| Package only | IMPORTED (3) | `import_success` |

A success emits 1 only in its own field. FAIL (0) emits 0 only for the
intended level, including download failures. SKIPPED (2) and NOT_RUN (4)
emit no success field. Only PASS sets `last_success_timestamp_seconds`.
Legacy failures without a determinable level retain their result code and
are omitted from rates. Create separate panels for each level.

The Prometheus file preserves the prior last success on disk. Influx consumers
look back across samples. Keep manual retries separate from scheduled checks.
Use the JSON for diagnosis when the latest result is a failure.

## CircleCI and publishing

Run the live workflow with `run_live=true`, `export_influx=true`,
`metrics_environment=test` and `suite=manual`. The extra artifact is
`reports/smoketest-metrics.influx`. Normal push and PR jobs need no metrics
credentials. A reviewed schedule can use `suite=weekly` and
`metrics_environment=production`. Labels alone do not authenticate a run.

Use a separate trusted job or machine with a write-only credential. Verify
the source project, protected revision, scheduled trigger, expected domains,
labels and age before sending. Never execute artifact contents. For example,
on the publisher host with an operator-owned mode 0600 curl config containing
the HTTPS write URL and authentication, send a validated batch with

```sh
curl -q --config "$METRICS_CURL_CONFIG" --proto '=https' --max-time 10 \
  --fail --silent --show-error --output /dev/null \
  --header 'Content-Type: text/plain' --data-binary @metrics.influx
```

Require a 2xx response in your publisher and reject redirects. Keep write
tokens away from test code, PRs, forks, logs and artifact storage. Use your
backend's authentication scheme and verify the field mapping in its explorer.

## Example Grafana panels

For a backend mapping Influx measurement and field names to
`measurement_field`, use instant PromQL queries. These examples allow 36 hours
for daily reports. Repeat per expected runner.

```promql
last_over_time(ha_smoketest_result{runner="circleci",environment="production",suite="daily",scope="full"}[36h])
absent_over_time(ha_smoketest_run_completed_timestamp_seconds{runner="circleci",environment="production",suite="daily",scope="full"}[36h])
100 * avg_over_time(ha_smoketest_success{runner="circleci",environment="production",suite="daily",scope="full"}[14d])
count_over_time(ha_smoketest_success{runner="circleci",environment="production",suite="daily",scope="full"}[14d])
100 * avg_over_time(ha_smoketest_platform_success{runner="circleci",environment="production",suite="daily",scope="full"}[14d])
count_over_time(ha_smoketest_platform_success{runner="circleci",environment="production",suite="daily",scope="full"}[14d])
```

Display the sample count with the pass rate. It measures observed executions,
not continuous availability. A textfile is scraped repeatedly, so use it for
current state and freshness, not counting executions. Remove the publishing
step to disable delivery. Remove obsolete textfiles and alerts separately.

## Daily collection

Try the credential-free profile on a machine with Docker or a CircleCI
machine executor. No sibling checkouts or .env files are required.

```sh
ha-smoketest check-env --config examples/daily.yaml
ha-smoketest run --config examples/daily.yaml
```

The profile uses the latest releases of ten custom integrations. USCCB
and Eversource run their public setup flows. EcoWater Cloud, Hero Health,
iGuardStove, Smart Oil Gauge, SunsetHue, VoIP.ms, eBay and Xfinity use
[`setup: platform`](configuration.md#platform-checks). The runner reads each
component's manifest and asks Home Assistant to resolve its Python requirements
inside the temporary container. This can download packages and execute third-party
code. Importing the component does not exercise login, webhooks or device data.

In [CircleCI schedule triggers](https://circleci.com/docs/guides/orchestrate/schedule-triggers/),
select the main branch, every day, once per day, and a UTC hour after the
daily feed is ready. Reuse an existing trigger if present. Use these parameters.

| Parameter | Value |
| --- | --- |
| run_live | true |
| config_path | examples/daily.yaml |
| only | empty |
| suite | daily |
| export_influx | true for a batch, false otherwise |
| metrics_environment | test for a pilot, production after verification |

Set a freshness window appropriate to your schedule, for example 36 hours
for a daily job. Schedule only one copy of the collection if using a separate
private workflow. No scheduling or delivery is enabled by installing the CLI.

For authenticated tests, copy `examples/collection.yaml` to an ignored file.
Enable one entry at a time and run `check-env` before a full flow. Isolate
accounts that rotate sessions, rate-limit or modify callbacks. Avoid putting
private credentials in a public project. Use separate reporting suites for
different coverage and keep imported checks out of pass-rate denominators.

The [transparent icon](assets/icon.png) works on light and dark backgrounds.
The [original logo and wordmark](assets/logo.webp) are available for light
surfaces. Use relative asset paths when publishing this directory as a site.
