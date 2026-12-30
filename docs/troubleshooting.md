# Troubleshooting a first check

Start from the checkout containing `custom_components/`. The commands
on this page use v0.9.0. For a development preview see
[install the CLI](developers.md#install-the-cli).

## Before starting a container

```sh
ha-smoketest doctor --checkout .
ha-smoketest check --dry-run
```

The checkout doctor checks Docker availability, temporary storage, the
selected component's manifest, the shape of its requirements list and
the output location. It ignores monitoring configuration and dotenv
files. It does not fetch packages or start containers. A local dry run
can validate the source snapshot even if Docker is unavailable.

| Symptom | Next step |
| --- | --- |
| Command not found | Check the active virtual environment or the tool installation directory on PATH. From the runner source use `uv run --locked ha-smoketest --help`. |
| Docker CLI missing | Install Docker on the machine running the check. Confirm `docker --version` works in that shell. |
| Docker engine unavailable | Start the daemon or Docker Desktop. Check `docker context show` and `docker info` as the same user. |
| Multiple domains found | Pass the same `--domain` to both commands. Use the folder name directly under `custom_components/`. |
| Invalid layout | Match the folder name to the manifest's `domain`. Include `__init__.py` and regular files instead of symlinks. |
| Invalid requirements | Use a JSON list of package requirement strings in the manifest. A valid declaration can still fail to install in HA. |
| Cannot write results | Use `--results-dir` with a writable directory for both commands. Check that output filenames are free of conflicting directories. |

## When a check fails

1. **Find the first failed target.** In a matrix, follow *Reused from*
   to the execution that produced the result. If the target had no
   image, check the registry and tag. For a failed `previous` lookup,
   try an explicit release tag.
2. **Identify what ran.** A package import covers the top-level module.
   A platform check also imports the detected platforms and config flow.
   A setup flow can contact a vendor. Use the
   [results guide](results.md) to distinguish these outcomes.
3. **Check the failure category.** For an import error, inspect the
   module and missing package in the sanitized JSON diagnostics. Check
   whether your dependency supports the Python version bundled with that
   HA release. Use `--import-only` to narrow a problem to the package.
4. **Inspect existing evidence first.** Run
   `ha-smoketest report smoketest-results/summary.json` for an offline
   view. For a failed setup flow, review the plan and use `check-env`
   before considering any new login. Keep credentials, raw logs and
   device details out of public bug reports.

A check failure returns 1. Input, Docker or report-writing errors return
2. A successful offline conversion returns 0 even when the original
check failed. Use the original check's exit code for CI.
