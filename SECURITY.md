# Security

Report vulnerabilities privately through [GitHub security advisories](https://github.com/andrewtryder/ha-smoketest/security/advisories/new)
when available, or contact the maintainer privately via their GitHub profile.
Include the revision and sanitized reproduction steps. Omit environment
files, tokens, device values, account identifiers and raw Home Assistant logs.

Use trusted integration revisions and disposable accounts. Integrations in a
single run share Home Assistant by default and can read its config. Isolate unrelated
trust levels in separate runs. Keep write credentials out of test jobs.

The [Compose runner](docs/docker.md) needs control of the local Docker daemon.
Treat the runner as host administrator code. Use a dedicated Docker host or VM
for untrusted integrations. Never forward the daemon socket into Home Assistant.
