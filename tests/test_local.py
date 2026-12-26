"""Local checkout and per-integration credential isolation tests."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from ha_smoketest import cli, config, runtime
from ha_smoketest.homeassistant import HomeAssistant


class LocalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "demo"
        self.component = self.repo / "custom_components" / "demo"
        self.component.mkdir(parents=True)
        (self.component / "__init__.py").write_text("")
        (self.component / "manifest.json").write_text('{"domain":"demo"}')
        self.staging = self.root / "staging"
        self.staging.mkdir()
        self.path = self.root / "runner" / "smoketest.yaml"
        self.path.parent.mkdir()
        self.path.write_text("""version: 1
integrations:
  example/demo:
    domain: demo
    local_path: ../demo
    env_file: ../demo/.env
    flow_steps:
      - step: user
        password: ${DEMO_PASS}
      - step: account
        optional: true
        account: ${ACCOUNT_ID}
  example/second:
    enabled: false
    domain: second
    env_file: ../second/.env
    flow_steps:
      - step: user
        password: ${DEMO_PASS}
""")
        (self.repo / ".env").write_text(
            "DEMO_PASS='literal # ${NO_EXPANSION} $(false)'\nEXTRA=unrelated\n"
        )
        empty = patch.dict(os.environ, {}, clear=True)
        empty.start()
        self.addCleanup(empty.stop)
        self.spec = config.load(self.path)["integrations"]["example/demo"]

    def test_login_uses_only_this_file(self):
        ha = HomeAssistant("http://127.0.0.1")
        ha.call = Mock(side_effect=[{"type": "form", "step_id": "user", "flow_id": "one"},
                                    {"type": "create_entry"}])
        ha.configure(self.spec)
        self.assertEqual(ha.call.call_args.args[1], {"password": "literal # ${NO_EXPANSION} $(false)"})
        self.assertNotIn("DEMO_PASS", os.environ)
        self.assertNotIn("EXTRA", config.environment(self.spec))
        other = config.load(self.path, include_disabled=True)["integrations"]["example/second"]
        self.assertEqual(config.environment(other), {})

    def test_shell_override_including_empty_value(self):
        for value in ("shell", ""):
            os.environ["DEMO_PASS"] = value
            self.assertEqual(config.environment(self.spec)["DEMO_PASS"], value)

    def test_offline_check_includes_disabled_only_by_request(self):
        args = ["check-env", "--config", str(self.path)]
        with (patch.object(cli, "run") as run, patch.object(runtime, "download") as download,
              redirect_stdout(io.StringIO()) as output):
            self.assertEqual(cli.main(args), 0)
            self.assertNotIn("second", output.getvalue())
            self.assertIn("conditional unset: ACCOUNT_ID", output.getvalue())
            self.assertEqual(cli.main(args + ["--include-disabled"]), 1)
            self.assertIn("second [disabled]: MISSING DEMO_PASS", output.getvalue())
            self.assertNotIn("literal", output.getvalue())
            self.assertNotIn("unrelated", output.getvalue())
            run.assert_not_called()
            download.assert_not_called()
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            cli.main(["run", "--config", str(self.path), "--include-disabled"])

    def test_unreadable_file_diagnostic(self):
        (self.repo / ".env").write_bytes(b"DEMO_PASS=private\xff")
        with redirect_stderr(io.StringIO()) as log:
            self.assertEqual(cli.main(["check-env", "--config", str(self.path)]), 2)
        self.assertNotIn("private", log.getvalue())

    def test_local_source_excludes_secrets_and_cache(self):
        for name in (".env", ".env.local", "demo.env", "secrets.yaml", "demo.pyc"):
            (self.component / name).write_text("unrelated")
        with patch.object(runtime, "download") as download:
            self.assertEqual(runtime.install("example/demo", self.spec, self.staging), "local")
            download.assert_not_called()
        self.assertEqual({p.name for p in (self.staging / "demo").iterdir()},
                         {"manifest.json", "__init__.py"})

    def test_custom_env_file_is_never_staged(self):
        self.spec["env_file"] = self.component / "local.conf"
        self.spec["env_file"].write_text("DEMO_PASS=example")
        runtime.install("example/demo", self.spec, self.staging)
        self.assertFalse((self.staging / "demo/local.conf").exists())

    def test_symlink_cannot_import_secrets(self):
        (self.component / "bad.py").symlink_to(self.repo / ".env")
        with self.assertRaises(runtime.Failure) as ctx:
            runtime.install("example/demo", self.spec, self.staging)
        self.assertEqual(ctx.exception.category, "download_failure")
        self.assertIn("symlink", ctx.exception.reason)
        self.assertFalse((self.staging / "demo").exists())

    def test_conflicting_sources(self):
        self.path.write_text(self.path.read_text().replace("    local_path:", "    version: v1\n    local_path:"))
        with self.assertRaises(config.Invalid):
            config.load(self.path)

    def auto_config(self):
        text = self.path.read_text().replace("    env_file: ../demo/.env\n", "")
        text = text.replace("    env_file: ../second/.env\n", "")
        text = text.replace("version: 1", "version: 1\nrunner:\n  env_root: ~/code")
        self.path.write_text(text)
        os.environ["HOME"] = str(self.root)
        for name in ("demo", "second", "unlisted"):
            repo = self.root / "code" / name
            repo.mkdir(parents=True)
            (repo / ".env").write_text(f"DEMO_PASS={name}-value\n")
        return self.root / "code"

    def test_root_sweep_is_scoped_and_offline(self):
        root = self.auto_config()
        (root / "unlisted/.env").write_bytes(b"invalid\xff")
        cfg = config.load(self.path, include_disabled=True)
        entries = cfg["integrations"]
        self.assertEqual(config.environment(entries["example/demo"]), {"DEMO_PASS": "demo-value"})
        self.assertEqual(config.environment(entries["example/second"]), {"DEMO_PASS": "second-value"})
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["check-env", "--config", str(self.path), "--include-disabled"]), 0)
        self.assertNotIn("-value", out.getvalue())
        self.assertNotIn("unlisted", out.getvalue())
        self.assertNotIn("DEMO_PASS", os.environ)

    def test_root_overrides(self):
        self.auto_config()
        spec = config.load(self.path, env_root=str(self.root))["integrations"]["example/demo"]
        self.assertIn("literal", config.environment(spec)["DEMO_PASS"])
        template = self.path.read_text()
        for path in ("../demo/.env", "false"):
            self.path.write_text(template.replace("    domain: demo", f"    domain: demo\n    env_file: {path}"))
            entry = config.load(self.path)["integrations"]["example/demo"]
            if path == "false":
                self.assertEqual(config.environment(entry), {})
            else:
                self.assertIn("literal", config.environment(entry)["DEMO_PASS"])

    def test_implicit_symlinks_are_rejected(self):
        root = self.auto_config()
        env = root / "demo/.env"
        env.unlink()
        env.symlink_to(root / "second/.env")
        with self.assertRaises(config.Invalid):
            config.environment(config.load(self.path)["integrations"]["example/demo"])

    def test_same_folder_requires_explicit_choice(self):
        self.auto_config()
        self.path.write_text(self.path.read_text().replace("example/second:", "another/demo:"))
        with self.assertRaises(config.Invalid):
            config.load(self.path, include_disabled=True)

    def test_default_does_not_search(self):
        self.auto_config()
        self.path.write_text(self.path.read_text().replace("runner:\n  env_root: ~/code\n", ""))
        spec = config.load(self.path)["integrations"]["example/demo"]
        self.assertEqual(config.environment(spec), {})
