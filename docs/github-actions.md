# Test a HACS pull request

Run this workflow alongside HACS, Hassfest and pytest.
[See what each check catches](developers.md#how-the-checks-work-together).

From a trusted integration checkout containing `custom_components/`, use
ha-smoketest 0.6.0 or later to generate the workflow. Replace `OWNER/REPO`
with the integration repository, for example `example/ha-weather`.

```sh
ha-smoketest init --github-actions --repo OWNER/REPO
```

Review `.github/workflows/ha-smoketest.yml` and commit it to your integration.
Copy the printed Markdown into your README if you want a badge. You can
omit `--repo` to get a placeholder. The generator works offline, reads no
dotenv file and leaves your README and any existing workflow untouched.
To update an existing workflow, generate a second copy in a temporary
checkout and compare the files.

## Choose a checkout and action revision

From a ha-smoketest source checkout, use `--output` for the integration
root. Select a domain if the repository contains multiple components.

```sh
uv run --locked ha-smoketest init --github-actions \
  --output ../ha-weather --repo example/ha-weather --domain weather_station
```

By default, an installed release uses its own action tag. For a reviewed,
immutable pin, add `--action-ref` followed by a full 40-character lowercase
commit SHA **from ha-smoketest**. Use the feature commit for preview testing.
A development checkout may still refer to the last published release.
Review the `uses` line and keep the action pin updated with Dependabot
or a reviewed PR.

## Read the checks

Each pull request runs two independent jobs on disposable GitHub-hosted
Linux runners. A failure on stable leaves beta running. Default-branch pushes
refresh the badge. **Actions → HA compatibility → Run workflow** also
works after merging. No schedule or secrets are required.

| What you see | What to do |
| --- | --- |
| `PLATFORM_OK` | Review the modules and resolved Home Assistant version in the job summary. |
| `import_failure` | Check the failed module and the manifest requirements, then reproduce with the command in the summary. |
| Runner error | Check Docker startup, the image tag and registry access. |
| Report unavailable | Run `ha-smoketest check --dry-run` and verify the checkout path and domain. |

Stable and beta sometimes resolve to the same Home Assistant build.
A green badge shows the workflow result for a push. It covers platform
imports only, and says nothing about vendor availability, account setup
or working entities. A new workflow may have no badge result until its
first default-branch push.

## Trust and customization

The workflow uses a read-only token and disables persisted checkout
credentials. Installing requirements and importing code can still execute
arbitrary code and use the network. Keep secrets out of these jobs, use
`pull_request` and avoid self-hosted runners for untrusted contributions.

For an existing workflow, see the [action inputs and report outputs](developers.md#github-actions).
Use [local comparison](developers.md#local-checkout) to reproduce both targets,
or a [separate monitoring project](standalone.md) for recurring checks.

## Optional weekly matrix

With v0.8.0 or later, generate a separate workflow in the integration checkout.

```sh
ha-smoketest init --github-actions --weekly
```

For a development preview, add `--action-ref` with a reviewed commit that
supports the matrix input. Review `.github/workflows/ha-smoketest-weekly.yml`
before committing. The template runs Mondays at 06:23 UTC or on manual
dispatch. No schedule is added by the regular generator. Keep this job
credential-free and use disposable runners.

To adapt an existing job, set the v0.8.0 action input
`matrix: stable,beta,previous` in one step. Replace the comma-separated
tags as needed, without spaces. This overrides `ha`. Separate jobs cannot
share duplicate detection. The job summary shows the comparison and the
`summary` output points to [matrix.json](developers.md#compatibility-matrix).
The single-file `junit` output is unset. Collect the per-target XML files
under the directory containing the matrix report.

## Download an HTML report

With v0.9.0, request `html: "true"`. The action exposes `outputs.html`
as an absolute path on the runner. The same input works for a single HA
tag or a comma-separated matrix. Save only the HTML artifact, including
when a check fails.

This example assumes v0.9.0 has been released. For preview testing,
replace `v0.9.0` with a reviewed commit from the report branch.

```yaml
name: Integration report
on: [pull_request, workflow_dispatch]
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: andrewtryder/ha-smoketest@v0.9.0
        id: smoke
        with:
          matrix: stable,beta
          html: "true"
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        if: always() && steps.smoke.outputs.html != ''
        with:
          name: compatibility-report
          path: ${{ steps.smoke.outputs.html }}
          if-no-files-found: warn
          retention-days: 7
```

For a checkout containing several components, add `domain: your_domain`
under the action's `with`. A discovery failure can occur before a report
exists. Inspect the job summary and [troubleshooting guide](troubleshooting.md)
if the artifact is missing. Do not give pull request jobs vendor credentials.

### Render an existing summary in a later step

If a single-target step already produced JSON, render it without starting
Docker again. Use an installed v0.9.0 CLI and point to the earlier
step's summary. A separate output folder preserves the original report.

```yaml
- name: Render saved results
  if: always() && steps.smoke.outputs.summary != ''
  env:
    SUMMARY: ${{ steps.smoke.outputs.summary }}
  run: |
    if test -f "$SUMMARY"; then
      ha-smoketest report "$SUMMARY" --results-dir "$RUNNER_TEMP/rendered"
    fi
```
