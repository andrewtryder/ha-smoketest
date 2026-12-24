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

No daemon or CI account is needed. Cron has its own environment. For an
authenticated run, export only the required variables in a private wrapper
script outside this repository. Never put passwords on the command line.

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

This tests fresh installation from GitHub tag archives. It does not install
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
