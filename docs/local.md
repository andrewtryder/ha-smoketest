# Test a folder of HACS checkouts

Use this workflow when you have several integrations on your computer. For
one integration, use [check](developers.md). For scheduled checks against
published GitHub releases, use [init](standalone.md). A hosted runner cannot
read paths on your laptop.

## Start without accounts

From the ha-smoketest checkout, set up the [Python CLI](https://github.com/andrewtryder/ha-smoketest/blob/main/README.md#python-cli).
Use a fresh directory for your plan if you already have a private
`smoketest.yaml`. You can also pass `--output FILE` and then `--config FILE`.

```sh
uv run --locked ha-smoketest discover ~/code
uv run --locked ha-smoketest discover ~/code --output smoketest.yaml
uv run --locked ha-smoketest doctor
uv run --locked ha-smoketest run --isolate --junit
```

The first command only lists candidates. The second creates a platform
check for each domain. Review those paths before running the plan. Only
run code you trust. Each integration can execute Python, install dependencies
and make network requests during imports. The last command uses Docker and
gives each integration a fresh Home Assistant instance.

Discovery checks the supplied directory and its direct, non-hidden children
for `custom_components/<domain>/manifest.json` and `__init__.py`. It skips
invalid components and symlinked candidates. It never imports the package,
calls GitHub, starts Docker or reads dotenv values. A single checkout may
contain multiple domains. Two copies of the same domain require a choice.

Generated keys use `local/<domain>`, regardless of the checkout folder name.
Paths are relative to the plan. Keep it private and out of version control.
Existing files are never overwritten.

## Choose checks and map inputs

Instead of generating all platform checks, start the wizard with

```sh
uv run --locked ha-smoketest discover ~/code --interactive
```

For each candidate press Enter for a platform check, `s` to omit it or
`f` for a setup flow. For a flow, enter the **field names** expected in its
first `user` form. For example, enter `username password`. Accept each
suggested environment variable name or enter a different name such as
`SERVICE_LOGIN`. Never type a credential into the wizard. Answers are visible.

For a checkout named `thermostat` with domain `climate_demo`, the result
could look like this.

```yaml
version: 1
integrations:
  local/climate_demo:
    domain: climate_demo
    local_path: ../thermostat
    setup: flow
    flow_steps:
      - step: user
        username: ${SERVICE_LOGIN}
        password: ${CLIMATE_DEMO_PASSWORD}
    env_file: ../thermostat/.env
```

The wizard scaffolds one form with string inputs. Review the integration's
actual flow before running it. Add any required menu choices, typed settings,
extra steps and entity assertions in the [configuration](configuration.md).
An empty list of fields submits an empty user form. Values come from the
process environment first and then the checkout's `.env`. A setup can change
account settings or sessions. Use a test account. Run one setup at a time.

```sh
uv run --locked ha-smoketest doctor --only local/climate_demo
uv run --locked ha-smoketest run --only local/climate_demo --isolate
```

## Interpret the preflight

`doctor` calls Docker info with a timeout, tests temporary storage and,
when a plan is present, checks its syntax, output directory, local component
layout and required environment names. It does not pull images, contact
vendors, test logins or verify remote releases. Docker info targets your
active Docker context. No raw daemon errors or credential values are printed.

| Exit | What to do |
| --- | --- |
| 0 | Prerequisites passed. Without a default plan, only host checks ran. |
| 1 | Supply the required variable names listed for enabled integrations. |
| 2 | Fix a host, file or configuration error before starting Home Assistant. |

Use `doctor --config FILE --env-root DIR` to check a different plan and
dotenv root. Explicit `env_file` paths take precedence. Use
`check-env --include-disabled` for an offline audit including disabled entries.
