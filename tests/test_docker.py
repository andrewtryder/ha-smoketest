"""Opt-in test against the real HA image. Check release and local inputs."""

import io
import json
import os
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from ha_smoketest import cli, runtime


@unittest.skipUnless(os.getenv("TEST_DOCKER") == "1", "requires a local Docker engine")
class DockerTest(unittest.TestCase):
    def test_disposable_instance(self):
        fixture = Path(__file__).parent / "fixtures" / "smoke_demo"
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for file in fixture.iterdir():
                if file.is_file():
                    archive.write(file, "demo/custom_components/smoke_demo/" + file.name)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("""version: 1
integrations:
  local/demo:
    domain: smoke_demo
    version: v1
    flow_steps:
      - step: user
        value: 42
""")
            with (
                patch.object(runtime, "download", return_value=data.getvalue()),
                patch.object(runtime, "docker", wraps=runtime.docker) as docker,
            ):
                result = cli.main(["run", "--config", str(path), "--track-entities", "--html"])
            html = (path.parent / "smoketest-results/report.html").read_text()
            self.assertIn("1 healthy", html)
            self.assertNotIn("entity_health", html)
            summary = json.loads((path.parent / "smoketest-results/summary.json").read_text())
            self.assertEqual(result, 0, summary)
            self.assertEqual(summary["results"][0]["entities"]["healthy"], 1)
            self.assertEqual(summary["schema_version"], "1.1")
            self.assertEqual(list(summary["results"][0]["entity_health"].values()), ["healthy"])
            self.assertEqual(summary["homeassistant_target"], "stable")
            self.assertTrue(summary["runner_version"])
            name = next(call.args[2] for call in docker.call_args_list if call.args[0] == "create")
            self.assertEqual(runtime.docker("ps", "-aq", "--filter", f"name=^{name}$"), "")

    def test_install_requirements_without_setup(self):
        fixture = Path(__file__).parent / "fixtures" / "smoke_demo"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            component = root / "demo/custom_components/smoke_demo"
            shutil.copytree(fixture, component)
            manifest = component / "manifest.json"
            data = json.loads(manifest.read_text())
            data["requirements"] = ["voluptuous>=0.13.1"]  # bundled with HA
            manifest.write_text(json.dumps(data))
            path = root / "config.yaml"
            path.write_text("""version: 1
integrations:
  local/demo:
    domain: smoke_demo
    local_path: demo
    setup: install_only
    install_requirements: true
""")
            result = cli.main(["run", "--config", str(path)])
            summary = json.loads((root / "smoketest-results/summary.json").read_text())
            self.assertEqual(result, 0, summary)
            self.assertEqual(summary["results"][0]["status"], "IMPORTED")

    def test_platform_in_real_home_assistant(self):
        fixture = Path(__file__).parent / "fixtures" / "smoke_demo"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            component = root / "demo/custom_components/smoke_demo"
            shutil.copytree(fixture, component)
            config = root / "plan.yaml"
            config.write_text("""version: 1
integrations:
  local/demo:
    domain: smoke_demo
    local_path: demo
    setup: platform
""")
            self.assertEqual(cli.main(["run", "--config", str(config)]), 0)
            report = json.loads((root / "smoketest-results/summary.json").read_text())
            row, = report["results"]
            self.assertEqual(row["status"], "PLATFORM_OK")
            self.assertEqual(row["diagnostics"]["modules"], ["config_flow", "sensor"])
            self.assertIsNone(row["config_entry_state"])

    def test_local_checkout(self):
        fixture = Path(__file__).parent / "fixtures" / "smoke_demo"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(fixture, root / "demo/custom_components/smoke_demo")
            (root / "demo/.env").write_text("DEMO_READING=42\n")
            path = root / "config.yaml"
            path.write_text("""version: 1
runner:
  env_root: .
integrations:
  local/demo:
    domain: smoke_demo
    local_path: demo
    flow_steps:
      - step: user
        value: ${DEMO_READING}
""")
            with patch.object(runtime, "download") as download:
                result = cli.main(["run", "--config", str(path)])
                download.assert_not_called()
            summary = json.loads((root / "smoketest-results/summary.json").read_text())
            self.assertEqual(result, 0, summary)
            self.assertEqual(summary["results"][0]["release"], "local")
            self.assertEqual(summary["results"][0]["entities"]["healthy"], 1)

    def test_broken_dependency_reports_guidance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            component = root / "custom_components/weather_demo"
            component.mkdir(parents=True)
            (component / "manifest.json").write_text(json.dumps({
                "domain": "weather_demo", "name": "Weather demo", "version": "1.0.0",
                "requirements": [],
            }))
            (component / "__init__.py").touch()
            (component / "sensor.py").write_text("import missing_smoketest_fixture_dependency")
            code = cli.main(["check", str(root), "--html", "--results-dir", str(root / "out")])
            self.assertEqual(code, 1)
            self.assertIn("Check imports", (root / "out/report.html").read_text())
            row, = json.loads((root / "out/summary.json").read_text())["results"]
            self.assertEqual(row["failure_category"], "import_failure")
