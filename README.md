# ha-smoketest

Run Home Assistant custom integrations in one disposable Docker container. Get a
pass/fail summary, then remove the container and its data. Run it from a terminal
or cron on a machine with a local Docker engine.

**Early development.** Start with the two public examples. They fetch USCCB
readings and Eversource rates without vendor credentials. A live test depends
on those services being reachable from your network.

## Quick start

You need Python 3.11 or newer, a local Docker engine with the Docker CLI on
your PATH, and internet access. These commands assume a Linux shell.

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
  and can fail for packages that require HA to install dependencies first.
- The default startup and per-integration timeouts are 180 seconds each.
  See [the starter config](smoketest.example.yaml) for the settings.

[The larger example](examples/collection.yaml) covers ten repositories.
Eight are disabled by default. Review account behavior before enabling them.
Use separate test accounts where possible. Never poll an EcoWater account
alongside an existing instance. VoIP.ms must have automatic webhook management
disabled. Xfinity's Browserless flow sends credentials to an external service
and may incur charges. eBay is import-only.

## Results and limits

The runner stages each selected release, starts HA on a random loopback port,
creates a temporary admin, drives the flows in order, and polls readiness.
One failed integration does not stop the others. A final container log check
flags ERROR lines containing the component's Python logger. The CLI prints
a table and replaces `smoketest-results/summary.json` relative to the config
directory. It omits raw logs, credentials, state values and attributes.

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

Please include the HA version, integration
tag and sanitized failure reason in bug reports.

## License

[MIT](LICENSE)
