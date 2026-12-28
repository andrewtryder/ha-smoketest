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
Before Release Please bumps the package version, a development checkout can
still generate a v0.5.0 reference, which lacks job summaries. Review the
`uses` line after generating. Keep the action pin updated with Dependabot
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
