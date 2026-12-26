"""The generated project must work without the maintainer's checkout or accounts."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from ha_smoketest import cli, config, project


class ProjectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "my checks"
        self.err = self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(redirect_stdout(StringIO()))

    def generate(self, *entries):
        return cli.main(["init", "--output", str(self.output), *entries])

    def test_multiple_integrations_offline(self):
        with patch("ha_smoketest.runtime.download") as download, patch("ha_smoketest.runtime.docker") as docker:
            self.assertEqual(self.generate("Owner/custom-tools=tools@v1.4.0", "org/readings=readings"), 0)
            plan = self.output / "checks.yaml"
            self.assertEqual(cli.main(["check-env", "--config", str(plan)]), 0)
            items = config.load(plan)["integrations"]
            self.assertEqual(list(items), ["Owner/custom-tools", "org/readings"])
            self.assertEqual([v["version"] for v in items.values()], ["v1.4.0", "latest"])
            for spec in items.values():
                self.assertEqual(spec["setup"], "platform")
                self.assertNotIn("env_file", spec)
                self.assertEqual(spec["flow_steps"], [])
            download.assert_not_called()
            docker.assert_not_called()

    def test_standalone_project(self):
        with patch.object(project.metadata, "version", return_value="1.2.3"):
            self.assertEqual(self.generate("org/repo=demo"), 0)
        service = yaml.safe_load((self.output / "compose.yaml").read_text())["services"]["smoke"]
        self.assertEqual(service["image"], "ghcr.io/andrewtryder/ha-smoketest:v1.2.3")
        self.assertIn("/results/metrics.prom", service["command"])
        self.assertTrue(any(v["source"] == "./checks.yaml" and v["read_only"] for v in service["volumes"]))
        self.assertNotIn("env_file", service)
        ci = yaml.safe_load((self.output / ".circleci/config.yml").read_text())
        self.assertFalse(ci["parameters"]["run_smoke"]["default"])
        self.assertIn("machine", ci["jobs"]["smoke"])
        self.assertEqual(ci["workflows"]["smoke-tests"]["when"]["and"], [
            {"equal": ["main", "<< pipeline.git.branch >>"]},
            {"or": [{"equal": ["schedule", "<< pipeline.trigger.type >>"]}, "<< pipeline.parameters.run_smoke >>"]},
        ])
        self.assertIn("v1.2.3", (self.output / "README.md").read_text())
        self.assertIn(".env", (self.output / ".gitignore").read_text().splitlines())

    def test_errors_do_not_leave_partial_projects(self):
        for bad in ("not-a-repo", "../escape=name", "other/repo=demo", "ORG/REPO=other",
                    "other/repo=Foo", "org/b=b@", "org/b=b@../bad"):
            with self.subTest(bad=bad):
                self.assertEqual(self.generate("org/repo=demo", bad), 2)
                self.assertFalse(self.output.exists())
        with patch.object(project.resources, "files") as folder:
            folder.return_value.joinpath.return_value.joinpath.side_effect = OSError
            self.assertEqual(self.generate("org/repo=demo"), 2)
            self.assertFalse(self.output.exists())

    def test_never_overwrite_even_via_link(self):
        original = self.output.parent / "existing"
        original.mkdir()
        (original / "checks.yaml").write_text("saved")
        self.output.symlink_to(original, target_is_directory=True)
        self.assertEqual(self.generate("org/repo=demo"), 2)
        self.output = original
        self.assertEqual(self.generate("org/repo=demo"), 2)
        self.assertEqual((original / "checks.yaml").read_text(), "saved")
