# Configuration and credentials

Run commands from your ha-smoketest checkout after [installation](developers.md#run-from-a-source-checkout).

## Optional readings

If a sensor legitimately starts in state `unknown`, use
[`expect.allow_unknown`](regressions.md#functional-checks) for
regression comparisons. Use an exact ID or, with v0.9.0, a unique selector
such as `sensor.*_last_delivery`. The minimum healthy count and required
entity checks still apply.

## Use existing local checkouts and .env files

Use one directory for your checkouts. The [collection](https://github.com/andrewtryder/ha-smoketest/blob/main/examples/collection.yaml)
sets `runner.env_root: ~/code`. For `owner/example`, this looks up
`~/code/example/.env` only when the entry needs a variable. It never searches
unlisted repositories or combines the files. Review your config before using it.
To check the collection directly, without changing your private configuration:

```sh
uv run --locked ha-smoketest check-env --config examples/collection.yaml --include-disabled --env-root ~/code
```

To use your own repos, copy the collection if you do not already have a config.
Edit the repository keys, domains, steps and `${NAME}` placeholders to match your
integrations. The following commands preserve an existing config.

```sh
test -e smoketest.yaml || cp examples/collection.yaml smoketest.yaml
uv run --locked ha-smoketest validate
uv run --locked ha-smoketest check-env --include-disabled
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
  are sent to the disposable HA instance. By default, all selected integrations
  share that instance. Use `run --isolate` to stage one integration at a time in
  a fresh HA container. Use `--only OWNER/REPO` to select just one account.
  Keep unrelated trust levels in separate jobs.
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
  See [the starter config](https://github.com/andrewtryder/ha-smoketest/blob/main/smoketest.example.yaml) for the settings.

## Platform checks

Use `setup: platform` to catch incompatible HA imports without supplying a
vendor login. The runner imports the package, the config flow if declared or
present, and the installed HA version's platform modules found as Python
files or packages. Include `modules` to require specific submodules even if
a later release removes them. Use simple module names without file extensions.

```yaml
version: 1
integrations:
  owner/ha-example:
    domain: example
    setup: platform
    modules: [config_flow, sensor, binary_sensor]
```

Discovery also runs when `modules` is omitted. A package with no modules
to check fails. Use `install_only` for just the package. Platform checks
resolve manifest dependencies by default. Set `install_requirements: false`
to opt out. Both modes execute third-party code inside HA's container.
They never submit a form or invoke setup. Imports themselves can have side
effects. Use reviewed releases and keep sensitive flows in separate runs.

[The larger example](https://github.com/andrewtryder/ha-smoketest/blob/main/examples/collection.yaml) covers ten repositories.
Eight are disabled by default. Review account behavior before enabling them.
Use separate test accounts where possible. Never poll an EcoWater account
alongside an existing instance. VoIP.ms must have automatic webhook management
disabled. Xfinity's Browserless flow sends credentials to an external service
and may incur charges. eBay is import-only.
