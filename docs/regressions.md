# Compare with a known good run

A successful import can hide a missing module. A loaded integration can
lose sensors and still meet its minimum entity count. Use a baseline to
catch changes like these. Comparison is optional and never accepts a new
baseline automatically.

## Try it on a checkout

Start in a trusted integration repository with Docker running. Use a
separate file per integration and requested Home Assistant tag.

```sh
ha-smoketest check --ha stable
ha-smoketest baseline --input smoketest-results/summary.json
ha-smoketest check --ha stable --baseline .ha-smoketest/baseline.json
```

The first command checks platform imports without submitting a configuration
flow. The second command accepts the completed report offline. The last
command compares the next run with it. A removed module produces a
`missing_modules` signal even if the remaining imports pass. The two
numbers represent the original module count and how many of those modules
remain. A new module cannot mask a removed one.

## Compare existing reports offline

```sh
ha-smoketest baseline --input known-good/summary.json --output stable.json
ha-smoketest compare --input candidate/summary.json --baseline stable.json
ha-smoketest compare --input candidate/summary.json --baseline stable.json --fail-on-regression
```

These commands read JSON only. They never start Docker, load credentials or
repeat a vendor login. Use reports produced with target metadata (v0.7+).
Use one target at a time with `--baseline`. Comparing across releases or
different resolved versions of the same tag is intentional. Use separate
files for different accounts, environments and suites.

- A baseline requires a complete, passing selection with no skips, failures,
  infrastructure errors or `--only` filter. Inspect the report first.
- The default file is `.ha-smoketest/baseline.json`. Add that path to your
  project's ignore file for private checks. To accept a reviewed change,
  repeat the baseline command with `--replace`. Existing files must be
  valid baselines for the same target. Keep the baseline outside the
  results directory.
- Comparisons warn by default. Add `--fail-on-regression` to return 1 on
  changes. A failed run still returns 1 and errors return 2. Invalid inputs
  return 2. A strict comparison can fail the suite while individual imports
  or flows still pass. JUnit then includes a separate baseline failure.
- Inline comparisons add `regressions` to `summary.json`. Each signal contains
  a domain, kind, previous and current value. Even with `--clean-on-success`,
  a run with signals keeps its report. Use a fresh results directory when
  capturing a baseline to avoid reading a leftover file.

## Functional checks

Only use `run` when you intend to execute the configured flows. The comparison
uses the results of that same run. It flags dropped integrations, changes
in check type, failed checks, decreases in total or healthy entity counts,
increases in unknown or unavailable counts, and setup times that at least
double **and** increase by five seconds or more. Timing is advisory by default.

For a sensor that legitimately reports `unknown` until the first delivery,
add its exact ID to `expect.allow_unknown`. Starting in v0.9.0, use
`domain.*_suffix` when the device prefix varies across installations.

```yaml
expect:
  min_entities: 1
  entity_ids: [sensor.example_level]
  allow_unknown: [sensor.example_last_event, sensor.*_last_delivery]
  report_entities:
    level: sensor.example_level
    last_delivery: sensor.*_last_delivery
```

An allowed unknown counts as expected only for comparison. It cannot
satisfy readiness, hide an unavailable entity or override a required ID.
The report and metrics retain the actual counts. Each selector must match
exactly one enabled entity in this entry, even if only one of several
matches is unknown. For multiple tanks, list their exact IDs instead.
Zero matches grant no exception. Use `report_entities` to see a missing or
ambiguous match. A selector overlapping any required ID fails validation.

### Understand an unknown count

A fresh button may never have been pressed and an event may never have
fired. Each flow snapshot splits its raw unknown count into three groups.

- **Optional** covers literal `unknown` states on uniquely matched `allow_unknown` entities.
- **Uninitialized** covers other non-required buttons and events with
  literal `unknown`. This is a startup heuristic. Require an ID explicitly
  if its initial state matters.
- **Unexpected** covers the rest, including missing or empty states for
  enabled entries. Unavailable entities retain their own count.

Only the first two groups are discounted in baseline comparisons. The
`entity_diagnostics.unknown_by_type` counts give a second view of the same
unknowns (sensor, binary sensor, button, event, other). Do not add the two
views together. Influx and Prometheus expose `unknown_<group>`,
`unknown_<type>` and `healthy_or_expected` alongside the original metrics.

The optional `report_entities` map watches up to 16 entities. Pick public
aliases of up to 32 lowercase letters or underscores starting with a letter.
Use an exact ID or `domain.*_suffix` for a varying device prefix. Matching
is limited to this entry's enabled entities. A selector cannot waive a failure.
Only the alias and health category appear in `entity_diagnostics.observed`.
Each `state_<alias>` metric uses 0 healthy, 1 unknown, 2 unavailable, 3 missing,
4 empty or 5 ambiguous. No matching IDs or state values are exported.
Keep private names out of aliases and required IDs. Existing required-entity
diagnostics still include configured IDs.

### Track individual changes

Use `run --track-entities` for the first report to detect replacements
even when counts stay flat. A tracked baseline automatically enables tracking
on subsequent inline comparisons. Offline candidates must also be tracked.
The optional inventory contains SHA-256 fingerprints of entity IDs and
health categories only. It is pseudonymous and guessable. Treat it as
private. Baselines exclude raw IDs, values, attributes, credentials and
log text. No inventory goes into metrics. Entity-level and aggregate signals
can describe the same change.

## CI and monitoring

The [GitHub Action](github-actions.md) accepts a baseline file on the runner.
Restore a reviewed artifact from a successful default-branch build or use a
reviewed, credential-free platform baseline. Keep baseline promotion separate
from pull request jobs. Never grant a PR job access to vendor secrets.

```yaml
with:
  ha: stable
  baseline: .ci/stable.json
  fail-on-regression: "true"
```

On CircleCI or your own host, persist just the reviewed baseline between jobs
and supply its path to `check` or `run`. For a metrics-only deployment, compare
historical counts and setup times in your monitoring backend. Aggregates
cannot detect individual replacements. See [reporting](results.md).
