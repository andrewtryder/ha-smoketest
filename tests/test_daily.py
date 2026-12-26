from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from ha_smoketest import config, runtime


class DailyCollectionTests(unittest.TestCase):
    def test_public_profile(self):
        daily = config.load(Path("examples/daily.yaml"))["integrations"]
        all_entries = config.load(Path("examples/collection.yaml"), include_disabled=True)["integrations"]
        self.assertEqual({k: v["domain"] for k, v in daily.items()},
                         {k: v["domain"] for k, v in all_entries.items()})
        full = {s["domain"] for s in daily.values() if s["setup"] == "flow"}
        self.assertEqual(full, {"usccb_daily_readings", "eversource_rates"})
        for spec in daily.values():
            self.assertFalse(config.variables(spec)[0])
            self.assertNotIn("env_file", spec)
            if spec["setup"] != "flow":
                self.assertEqual(spec["setup"], "platform")
                self.assertEqual(spec["flow_steps"], [])
                self.assertTrue({"config_flow", "sensor"} <= set(spec["modules"]))
                self.assertTrue(spec["install_requirements"])

    def test_requirements_setting(self):
        data = yaml.safe_load(Path("examples/daily.yaml").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.yaml"
            for repo, value in (("ha-herohealth", "yes"), ("ha-eversource", True)):
                data["integrations"]["andrewtryder/" + repo]["install_requirements"] = value
                path.write_text(yaml.safe_dump(data))
                with self.assertRaises(config.Invalid):
                    config.load(path)
                del data["integrations"]["andrewtryder/" + repo]["install_requirements"]

    def test_import_does_not_install_by_default(self):
        with patch.object(runtime, "docker") as docker:
            runtime.import_component("example", "demo")
            self.assertEqual(docker.call_args.args[-1], "skip")
            runtime.import_component("example", "demo", install_requirements=True)
            self.assertEqual(docker.call_args.args[-1], "install")
            compile(docker.call_args.args[-3], "container.py", "exec")
