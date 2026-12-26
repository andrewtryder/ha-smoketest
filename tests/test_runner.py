import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from websockets.sync.server import serve

from ha_smoketest import cli, config, runtime
from ha_smoketest.homeassistant import Failure, HomeAssistant


def archive(domain="demo", extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        prefix = f"repo-v1/custom_components/{domain}/"
        z.writestr(prefix + "manifest.json", json.dumps({"domain": domain}))
        z.writestr(prefix + "__init__.py", "")
        if extra:
            z.writestr(prefix + extra, "malformed")
    return stream.getvalue()


class RunnerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.path = self.base / "smoketest.yaml"
        self.path.write_text("""version: 1
integrations:
  example/demo:
    domain: demo
    flow_steps:
      - step: user
        password: ${FAKE_PASSWORD}
      - step: account
        optional: true
        id: ${UNSET_ACCOUNT}
    expect:
      entity_ids: [sensor.value]
""")
        self.cfg = config.load(self.path)

    def test_examples(self):
        for filename in ("smoketest.example.yaml", "examples/collection.yaml"):
            self.assertEqual(len(config.load(Path(filename))["integrations"]), 2)

    def test_only(self):
        with self.assertRaises(config.Invalid):
            config.load(self.path, "someone/else")

    def test_invalid(self):
        for edit in ("domain: demo\n    enabled: 'false'", "domain: demo\n    domain: sample",
                     "domain: ../escape", "domain: voipms", "domain: demo\n    typo: true"):
            with self.subTest(edit=edit), self.assertRaises(config.Invalid):
                p = self.base / "bad.yaml"
                p.write_text(self.path.read_text().replace("domain: demo", edit))
                config.load(p)

    def test_literal_secret_is_never_printed(self):
        self.path.write_text(self.path.read_text().replace("${FAKE_PASSWORD}", "private"))
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(cli.main(["validate", "--config", str(self.path)]), 2)
        self.assertNotIn("private", log.getvalue())

    def test_archive_traversal_cleans_partial_files(self):
        with self.assertRaises(ValueError):
            runtime.extract(archive(extra="../evil"), self.base, "demo")
        self.assertFalse((self.base / "evil").exists())
        self.assertFalse((self.base / "demo").exists())

    def test_teardown_when_start_fails(self):
        with patch.object(runtime, "docker", side_effect=["", "", TimeoutError(), ""]) as docker:
            with self.assertRaises(Failure) as ctx, runtime.container(self.base, self.cfg["homeassistant"]):
                self.fail()
        self.assertEqual(ctx.exception.category, "ha_startup_failure")
        self.assertEqual(ctx.exception.reason, "docker start failed")
        self.assertEqual(docker.call_args.args[:3], ("rm", "--force", "--volumes"))

    def test_flow_errors_no_retry(self):
        ha = HomeAssistant("http://127.0.0.1")
        ha.call = Mock(return_value={"type": "form", "errors": {"base": "invalid_auth"}})
        with self.assertRaisesRegex(Failure, "invalid_auth"):
            ha.configure(self.cfg["integrations"]["example/demo"])
        ha.call.assert_called_once()

    def test_menu(self):
        ha = HomeAssistant("http://127.0.0.1")
        ha.call = Mock(side_effect=[{"type": "menu", "step_id": "user", "flow_id": "abc"},
                                    {"type": "create_entry"}])
        ha.configure({"domain": "demo", "flow_steps": [{"step": "user", "menu": "account"}]})
        self.assertEqual(ha.call.call_args.args[1], {"next_step_id": "account"})

    def test_logs(self):
        with patch.object(runtime, "docker", return_value=(
            "ERROR [custom_components.demo.api] test\nWARNING [custom_components.other] test"
        )):
            self.assertEqual(runtime.log_errors("container", ["demo", "other"]), {"demo"})

    def test_websocket_registry(self):
        def handler(ws):
            ws.send('{"type":"auth_required"}')
            if json.loads(ws.recv()).get("access_token") != "fake":
                return
            ws.send('{"type":"auth_ok"}')
            if json.loads(ws.recv())["type"] == "config/entity_registry/list":
                ws.send('{"id":1,"success":true,"result":[{"entity_id":"sensor.value"}]}')

        with serve(handler, "127.0.0.1", 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                ha = HomeAssistant(f"http://127.0.0.1:{server.socket.getsockname()[1]}")
                ha.token = "fake"
                ha.deadline = time.monotonic() + 5
                self.assertEqual(ha.registry(), [{"entity_id": "sensor.value"}])
            finally:
                server.shutdown()
                thread.join(3)

    def test_skips(self):
        ha = HomeAssistant("http://127.0.0.1")
        ha.call = Mock(return_value={"type": "form", "step_id": "user", "flow_id": "abc"})
        row = {"domain": "demo", "entities": {}}
        with patch.dict(os.environ, {}, clear=True):
            cli.check_entry(ha, "container", self.cfg["integrations"]["example/demo"], row, 10)
        self.assertEqual(row["status"], "SKIPPED")
        self.assertIn("FAKE_PASSWORD", row["reason"])
        ha.call.assert_called_once()

    def test_http_lifecycle(self):
        submitted = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                data = {
                    "/api/onboarding": [{"step": "user", "done": False}],
                    "/api/config": {"version": "test"},
                    "/api/config/config_entries/entry?domain=demo": [
                        {"entry_id": "abc", "state": "loaded"}],
                    "/api/states": [
                        {"entity_id": "sensor.value", "state": "42"},
                        {"entity_id": "sensor.empty", "state": "unknown"},
                        {"entity_id": "sensor.other", "state": "2"},
                    ],
                }
                self.reply(data[self.path])

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path.endswith("/flow/xyz"):
                    submitted.append(json.loads(body))
                self.reply({
                    "/api/onboarding/users": {"auth_code": "stub"},
                    "/auth/token": {"access_token": "fake-token"},
                    "/api/config/config_entries/flow": {
                        "flow_id": "xyz", "type": "form", "step_id": "user"},
                    "/api/config/config_entries/flow/xyz": {"type": "create_entry"},
                }[self.path])

            def reply(self, obj):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        calls = []

        def fake_docker(cmd, *args, **kwargs):
            calls.append(cmd)
            if cmd == "port":
                return f"127.0.0.1:{server.server_port}"
            return ""

        registry = [{"config_entry_id": "abc", "entity_id": "sensor.value"},
                    {"config_entry_id": "abc", "entity_id": "sensor.empty"},
                    {"config_entry_id": "def", "entity_id": "sensor.other"},
                    {"config_entry_id": "abc", "entity_id": "sensor.hidden", "disabled_by": "user"}]
        items = self.cfg["integrations"]
        self.cfg["integrations"] = {"example/bad": {"domain": "bad", "version": "latest"}, **items}
        with (
            patch.dict(os.environ, {"FAKE_PASSWORD": "synthetic-secret"}),
            patch.object(runtime, "docker", side_effect=fake_docker),
            patch.object(runtime, "download", side_effect=[
                ValueError("synthetic-secret"), b'{"tag_name":"v1"}', archive()]),
            patch.object(HomeAssistant, "registry", return_value=registry),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(cli.run(self.cfg, self.base), 1)
        report = (self.base / "smoketest-results/summary.json").read_text()
        self.assertEqual(submitted, [{"password": "synthetic-secret"}])
        for token in ("synthetic-secret", "fake-token", "sensor.empty", "sensor.other", "sensor.hidden"):
            self.assertNotIn(token, report + output.getvalue())
        self.assertNotIn('"42"', report)
        self.assertNotIn(" 42", output.getvalue())
        bad, good = json.loads(report)["results"]
        self.assertEqual((bad["status"], good["status"]), ("FAIL", "PASS"))
        self.assertEqual(
            (good["entities"]["healthy"], good["entities"]["total"]), (1, 2)
        )
        self.assertEqual(good["entities"]["unknown"], 1)
        self.assertEqual(good["entities"]["unavailable"], 0)
        self.assertEqual(
            good["required_entities"],
            [{"entity_id": "sensor.value", "state": "healthy", "passed": True}],
        )
        parsed = json.loads(report)
        self.assertEqual(parsed["schema_version"], "1.0")
        self.assertEqual(parsed["homeassistant_version"], "test")
        self.assertIsNotNone(parsed["run_id"])
        self.assertIsNotNone(parsed["started_at"])
        self.assertIsNotNone(parsed["finished_at"])
        self.assertIsNotNone(parsed["duration_seconds"])
        self.assertEqual(calls, ["pull", "create", "start", "port", "logs", "rm"])
