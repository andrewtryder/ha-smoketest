# Run ha-smoketest on a Docker server

For a project created with `ha-smoketest init`, follow the [standalone guide](standalone.md).
The examples below use a checkout of the runner repository.

This is a one-shot job. A trusted runner starts a disposable Home Assistant
container using the server's Docker engine. It installs the integrations,
writes a report and removes Home Assistant and its temporary configuration.
Use your existing scheduler to repeat it.

## First run

Use a Linux server with Docker Engine, Docker Compose v2, Git and internet
access. Run the following in a shell with permission to use Docker. You do
not need a host Python environment or an existing Home Assistant installation.

**Trust boundary.** The runner mounts the Docker socket. Anyone who controls
the runner can control the Docker host. Use a dedicated host or VM for
untrusted code. Review the image and checkouts before running. Never expose
the Docker daemon over unauthenticated TCP. Home Assistant receives neither
the socket nor the runner's environment.

```sh
git clone https://github.com/andrewtryder/ha-smoketest.git
cd ha-smoketest
docker compose run --rm --build smoke
cat smoketest-results/summary.json
```

The default [starter](https://github.com/andrewtryder/ha-smoketest/blob/main/smoketest.example.yaml) checks USCCB and Eversource
without vendor accounts. The first run downloads the runner dependencies and
the Home Assistant image. Subsequent runs can reuse the runner image.

| Host input or output | Inside the runner |
| --- | --- |
| `HA_SMOKETEST_CONFIG` (default `./smoketest.example.yaml`) | `/work/smoketest.yaml`, read-only |
| `HA_SMOKETEST_RESULTS` (default `./smoketest-results`) | `/results`, writable |
| Local Docker socket | `/var/run/docker.sock` |

Use a fresh results directory for each automated run. Exit 0 means the
checks met the configured policy, 1 indicates a failed check or required
skip, and 2 indicates configuration or infrastructure trouble. Docker can
also return its own startup errors. A failed preflight may produce no file.

## Use a release image

Starting with the first stable release **after v0.1.0**, GitHub Actions
publishes the runner for Linux AMD64 and ARM64 to GitHub Container Registry.
Once the package is public, try the bundled starter without cloning the repo.
Review the [release](https://github.com/andrewtryder/ha-smoketest/releases/latest)
before granting the image access to the host Docker socket.

```sh
image=ghcr.io/andrewtryder/ha-smoketest:latest
docker pull "$image"
docker run --rm "$image" validate
mkdir -p smoketest-results
docker run --rm --init --stop-timeout 45 \
  --mount type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock \
  --mount "type=bind,src=$PWD/smoketest-results,dst=/results" \
  "$image"
cat smoketest-results/summary.json
```

For scheduled runs, replace `latest` with the exact release tag (`vX.Y.Z`
or `X.Y.Z`) or pin the digest printed by `docker pull`. To use your own plan,
add `--mount "type=bind,src=$PWD/smoketest.yaml,dst=/work/smoketest.yaml,readonly"`
before `"$image"`. The Compose example above builds from source and works
independently of registry availability.

## Change the plan

Run the [daily collection](https://github.com/andrewtryder/ha-smoketest/blob/main/examples/daily.yaml) or provide your own
untracked configuration. The daily collection checks two public flows and
checks eight integrations’ platform modules. No login flows run for those eight.

```sh
HA_SMOKETEST_CONFIG=./examples/daily.yaml docker compose run --rm smoke

# Use this only if smoketest.yaml already contains your own plan.
HA_SMOKETEST_CONFIG=./smoketest.yaml docker compose run --rm smoke validate
```

Supplying CLI arguments replaces the image's default command. Include
`run --results-dir /results` when adding flags to keep reports on the host.

```sh
docker compose run --rm smoke run --results-dir /results \
  --only andrewtryder/ha-eversource --prometheus-file /results/metrics.prom
docker compose run --rm smoke export --input /results/summary.json --runner local
```

### Private configurations

Paths in YAML resolve inside the runner relative to `/work`. The full host
checkout and your home directory stay outside it. For example, if one entry
specifies `env_file: /inputs/vendor.env`, mount that file only for this run.
Use a file that exists, set restrictive file permissions and keep it out of
Git. Substitute the actual path and your own repository name.

```sh
export HA_SMOKETEST_CONFIG=./smoketest.yaml
docker compose run --rm -v "$HOME/private/vendor.env:/inputs/vendor.env:ro" \
  smoke check-env --only owner/ha-example
docker compose run --rm -v "$HOME/private/vendor.env:/inputs/vendor.env:ro" \
  smoke run --results-dir /results --only owner/ha-example
unset HA_SMOKETEST_CONFIG
```

For `local_path: /inputs/checkout`, also mount that integration's repository
at `/inputs/checkout:ro`. For `env_root`, mount the required per-repository
files in the matching directory structure. Host paths such as `~/code` are
not automatically visible to the runner. Compose reads its own project .env
for interpolation. It does not forward arbitrary variables to the service.

Keep credentials out of build arguments, image layers and checked-in YAML.
Integrations share an HA instance and can read its configuration by default.
Use `run --isolate` for separate instances or `--only` to select one. See the
[configuration guide](configuration.md) for setup side effects and opt-ins.

## Schedule on a server

Build once with `docker compose build smoke`. For a checkout at
`/opt/ha-smoketest`, this Linux cron example runs daily at 07:15 server
time, locks against overlap and isolates each report. Set PATH in the
crontab to include Docker and the Compose plugin location.

```cron
15 7 * * * cd /opt/ha-smoketest && HA_SMOKETEST_CONFIG=./examples/daily.yaml HA_SMOKETEST_RESULTS="./smoketest-results/$(date +\%s)" /usr/bin/flock -n .run.lock docker compose run --rm -T smoke
```

Retain or prune dated report directories according to your own policy.
Rebuild the runner after updating the checkout. Use `docker compose down`
to remove the Compose project network when retiring the job.

## Use CircleCI too

The same plan works in both locations. CircleCI's existing live workflow
runs the Python CLI on a machine executor. It does not need access to your
server. Configure `run_live=true`, `config_path=examples/daily.yaml` and
`suite=daily` on the hosted schedule. Keep cloud and home results separate
by runner. Both CI systems test the Compose path using a synthetic fixture.
No live checks, schedules or publishing are enabled by building the image.

See [CI and cron](ci.md) and [optional monitoring](monitoring.md) for
artifacts, freshness and an independent publishing process.

## How it works

- The runner uses the Docker CLI and the local daemon. It requires no
  privileged mode, Docker-in-Docker or host network mode.
- Keep the default Docker hostname. The runner uses its short container ID
  to share its network namespace with the disposable HA container. HA binds
  to loopback there. No HA port is published on the server.
- Only generated HA configuration and staged components are copied into
  the temporary HA volume. Input files and results stay with the runner.
- On interruption, allow time for cleanup. After an abrupt shutdown, inspect
  `docker ps -a --filter name=ha-smoketest-` and verify the exact stale
  container before removing it with its anonymous volume.
