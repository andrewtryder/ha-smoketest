"""Opt-in test against the real HA image. Only the GitHub download is replaced."""

import io
import json
import os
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
                result = cli.main(["run", "--config", str(path)])
            summary = json.loads((path.parent / "smoketest-results/summary.json").read_text())
            self.assertEqual(result, 0, summary)
            self.assertEqual(summary["results"][0]["healthy"], 1)
            name = next(call.args[2] for call in docker.call_args_list if call.args[0] == "create")
            self.assertEqual(runtime.docker("ps", "-aq", "--filter", f"name=^{name}$"), "")
