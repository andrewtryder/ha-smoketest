"""Check the boundary between the packaged CLI and the disposable HA instance."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from ha_smoketest import runtime
from ha_smoketest.reporting import Failure

SETTINGS = {"timezone": "UTC", "version": "stable"}


class ContainerRunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "custom_components").mkdir()
        (self.root / ".env").write_text("SYNTHETIC=private")
        self.enterContext(patch.dict(os.environ, {"HA_SMOKETEST_CONTAINER": "1"}))
        self.host = self.enterContext(patch.object(runtime.socket, "gethostname", return_value="abc012345678"))
        self.docker = self.enterContext(patch.object(runtime, "docker"))

    def test_runner_shares_only_network_and_copies_only_staged_inputs(self):
        with runtime.container(self.root, SETTINGS) as (name, url):
            self.assertEqual(url, "http://127.0.0.1:8123")
            config = self.root / "configuration.yaml"
            self.assertEqual(yaml.safe_load(config.read_text())["http"]["server_host"], "127.0.0.1")
        calls = [call.args for call in self.docker.call_args_list]
        self.assertEqual([c[0] for c in calls], ["pull", "create", "cp", "cp", "start", "rm"])
        self.assertIn("container:abc012345678", calls[1])
        for flag in ("--mount", "--publish", "--privileged", "--env"):
            self.assertNotIn(flag, calls[1])
        self.assertEqual(calls[2], ("cp", str(config), f"{name}:/config/configuration.yaml"))
        self.assertEqual(calls[3], ("cp", str(self.root / "custom_components"), f"{name}:/config/"))
        self.assertEqual(calls[-1], ("rm", "--force", "--volumes", name))

    def test_cleanup_on_copy_error(self):
        self.docker.side_effect = ["", "", subprocess.CalledProcessError(1, "cp"), ""]
        with self.assertRaises(Failure):
            with runtime.container(self.root, SETTINGS):
                self.fail("should not start after a failed copy")
        self.assertEqual([c.args[0] for c in self.docker.call_args_list], ["pull", "create", "cp", "rm"])

    def test_unexpected_hostname_rejected_before_contacting_daemon(self):
        self.host.return_value = "custom-hostname"
        with self.assertRaisesRegex(Failure, "default container hostname"):
            with runtime.container(self.root, SETTINGS):
                self.fail("unexpected hostname accepted")
        self.docker.assert_not_called()

    def test_native_runner_still_uses_read_only_binds(self):
        with patch.dict(os.environ, {"HA_SMOKETEST_CONTAINER": "0"}):
            self.docker.return_value = "127.0.0.1:42345"
            with runtime.container(self.root, SETTINGS) as (_, url):
                self.assertEqual(url, "http://127.0.0.1:42345")
        create = self.docker.call_args_list[1].args
        self.assertIn("127.0.0.1::8123", create)
        self.assertEqual(sum(s.endswith(",readonly") for s in create), 2)
        self.assertNotIn("--network", create)
