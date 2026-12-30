"""Local onboarding must never execute user code, print secrets or overwrite plans."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


from ha_smoketest import cli, config, runtime


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(chdir(self.root))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        self.docker = self.enterContext(patch.object(runtime, "docker", return_value="ok"))
        self.enterContext(patch.object(runtime, "download", side_effect=AssertionError))
        self.path = Path("smoketest.yaml")
        self.repo = Path("my repos/example")
        self.component(self.repo, "demo")

    def component(self, repo, domain):
        folder = repo / "custom_components" / domain
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text('{"domain":"' + domain + '"}')
        (folder / "__init__.py").write_text("raise AssertionError")
        return folder

    def wizard(self, *responses):
        with patch("builtins.input", side_effect=responses):
            return cli.main(["discover", "my repos", "-i"])

    def test_read_only_listing_and_portable_platform_plan(self):
        self.component(self.repo, "second")
        self.component(Path("my repos/outer/nested"), "nested")
        self.component(Path("my repos/.hidden"), "hidden")
        Path("my repos/alias").symlink_to(self.repo.resolve(), target_is_directory=True)
        with patch.object(config, "dotenv_values", side_effect=AssertionError):
            self.assertEqual(cli.main(["discover", "my repos"]), 0)
            self.assertIn("Found 2", self.out.getvalue())
            self.assertFalse(self.path.exists())
            self.assertEqual(cli.main(["discover", str(self.repo), "--output", str(self.path)]), 0)
        self.docker.assert_not_called()
        items = config.load(self.path)["integrations"]
        self.assertEqual(list(items), ["local/demo", "local/second"])
        for spec in items.values():
            self.assertEqual(spec["setup"], "platform")
            self.assertEqual(spec["local_path"], self.repo.resolve())
            self.assertNotIn("env_file", spec)
        self.assertNotIn(str(self.root), self.path.read_text())

    def test_reject_malformed_and_linked_manifests(self):
        manifest = self.repo / "custom_components/demo/manifest.json"
        manifest.write_text("PRIVATE")
        self.assertEqual(cli.main(["discover", "my repos"]), 2)
        manifest.rename("elsewhere")
        manifest.symlink_to(self.root / "elsewhere")
        self.assertEqual(cli.main(["discover", "my repos"]), 2)
        self.assertNotIn("PRIVATE", self.err.getvalue())

    def test_duplicate_requires_selection(self):
        self.component(Path("my repos/other"), "demo")
        self.assertEqual(cli.main(["discover", "my repos", "--output", str(self.path)]), 2)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.wizard("s", ""), 0)
        self.assertEqual(config.load(self.path)["integrations"]["local/demo"]["local_path"].name, "other")

    def test_cancel_invalid_and_no_overwrite(self):
        for inputs in (["s"], ["f", "step"], ["f", "password", "wrong!"], [KeyboardInterrupt]):
            self.assertEqual(self.wizard(*inputs), 2)
            self.assertFalse(self.path.exists())
        self.path.symlink_to("missing")
        self.assertEqual(self.wizard(), 2)
        self.assertFalse(Path("missing").exists())
        self.path.unlink()
        self.path.write_text("existing")
        self.assertEqual(self.wizard(), 2)
        self.assertEqual(self.path.read_text(), "existing")

    def test_credential_mapping_and_required_webhook_guard(self):
        self.component(self.repo, "voipms")
        (self.repo / ".env").write_text("LOGIN_NAME=PRIVATE\nVOIPMS_PASSWORD=PRIVATE\n")
        with patch.object(config, "dotenv_values", side_effect=AssertionError):
            self.assertEqual(self.wizard("s", "f", "username password", "LOGIN_NAME", ""), 0)
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        item = config.load(self.path)["integrations"]["local/voipms"]
        self.assertEqual(item["flow_steps"], [{"step": "user", "manage_webhook": False,
                                              "username": "${LOGIN_NAME}", "password": "${VOIPMS_PASSWORD}"}])
        self.assertEqual(cli.main(["doctor"]), 0)
        self.docker.assert_called_once_with("info", "--format", "{{.ServerVersion}}", timeout=10)
        self.assertNotIn("PRIVATE", self.out.getvalue() + self.err.getvalue() + self.path.read_text())
        self.assertFalse(Path("smoketest-results").exists())

    def test_missing_inputs_and_source(self):
        self.assertEqual(self.wizard("f", "password", "MISSING_TEST_PASSWORD"), 0)
        self.assertEqual(cli.main(["doctor"]), 1)
        self.assertIn("MISSING_TEST_PASSWORD", self.out.getvalue())
        (self.repo / "custom_components/demo/__init__.py").unlink()
        self.assertEqual(cli.main(["doctor"]), 2)
        self.assertIn("local_path", self.out.getvalue())

    def test_doctor_prerequisites_and_output(self):
        self.assertEqual(cli.main(["doctor"]), 0)
        self.assertEqual(cli.main(["doctor", "--config", "missing"]), 2)
        self.assertEqual(self.wizard(""), 0)
        Path("smoketest-results").touch()
        self.assertEqual(cli.main(["doctor"]), 2)
        self.assertIn("FAIL Results directory", self.out.getvalue())
        self.docker.side_effect = subprocess.CalledProcessError(1, "docker", stderr="PRIVATE")
        self.assertEqual(cli.main(["doctor"]), 2)
        self.assertIn("socket permissions", self.out.getvalue())
        self.assertNotIn("PRIVATE", self.out.getvalue())

    def test_doctor_checkout_never_imports_or_reads_dotenv_or_config(self):
        self.path.write_text("unrelated yaml")
        self.component(self.repo, "other")
        args = ["doctor", "--checkout", str(self.repo)]
        with patch.object(config, "dotenv_values", side_effect=AssertionError), \
                patch.object(config, "load", side_effect=AssertionError):
            self.assertEqual(cli.main(args), 2)
            self.assertIn("demo, other", self.out.getvalue())
            self.assertEqual(cli.main(args + ["--domain", "demo"]), 0)
            manifest = self.repo / "custom_components/demo/manifest.json"
            manifest.write_text('{"domain":"demo","requirements":"PRIVATE"}')
            self.assertEqual(cli.main(args + ["--domain", "demo"]), 2)
        self.assertNotIn("PRIVATE", self.out.getvalue() + self.err.getvalue())
        self.assertFalse(Path("smoketest-results").exists())
        self.assertTrue(all(call.args[0] == "info" for call in self.docker.call_args_list))
