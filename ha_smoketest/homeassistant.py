"""Client for the short-lived HA instance, with no redirects or HTTP proxies."""

import json
import re
import secrets
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from websockets.sync.client import connect

from .config import environment, payload


class Failure(Exception):
    """Fixed, safe reason for the summary."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class HomeAssistant:
    def __init__(self, url):
        self.url = url
        self.http = build_opener(ProxyHandler({}), NoRedirect())
        self.token = None
        self.deadline = 0

    def remaining(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    def call(self, path, body=None, *, form=False, timeout=None):
        req = Request(self.url + path)
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        if body is not None:
            if form:
                req.data = urlencode(body).encode()
                req.add_header("Content-Type", "application/x-www-form-urlencoded")
            else:
                req.data = json.dumps(body).encode()
                req.add_header("Content-Type", "application/json")
        with self.http.open(req, timeout=timeout or self.remaining()) as response:
            return json.load(response)

    def onboard(self, timeout):
        self.deadline = time.monotonic() + timeout
        while True:
            try:
                steps = self.call("/api/onboarding", timeout=min(5, self.remaining()))
                if any(step["step"] == "user" and not step["done"] for step in steps):
                    break
            except (URLError, OSError, ValueError):
                pass
            time.sleep(min(1, self.remaining()))
        client = self.url + "/"
        account = self.call("/api/onboarding/users", {
            "client_id": client, "name": "Smoke Test", "username": "smoketest",
            "password": secrets.token_urlsafe(32), "language": "en",
        })
        self.token = self.call("/auth/token", {
            "client_id": client, "code": account["auth_code"],
            "grant_type": "authorization_code",
        }, form=True)["access_token"]
        for step in steps:
            if step["done"] or step["step"] == "user":
                continue
            if step["step"] == "integration":
                self.call("/api/onboarding/integration",
                          {"client_id": client, "redirect_uri": client})
            elif step["step"] in ("core_config", "analytics"):
                self.call("/api/onboarding/" + step["step"], {})
        return self.call("/api/config")["version"]

    def configure(self, spec):
        values = environment(spec)
        path = "/api/config/config_entries/flow"
        result = self.call(path, {"handler": spec["domain"]})
        steps = iter(spec["flow_steps"])
        while result["type"] != "create_entry":
            kind = result["type"]
            if kind == "abort":
                raise Failure("flow aborted")
            if result.get("errors"):
                errors = result["errors"].values()
                for code in ("invalid_auth", "cannot_connect", "mfa_required", "rate_limited"):
                    if code in errors:
                        raise Failure(code)
                raise Failure("flow rejected input")
            if kind not in ("form", "menu"):
                raise Failure("unsupported flow type")
            for step in steps:
                if step["step"] == result["step_id"]:
                    break
                if not step.get("optional"):
                    raise Failure("unexpected step")
            else:
                raise Failure("unconfigured step")
            if (kind == "menu") != ("menu" in step):
                raise Failure("step type changed")
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", result["flow_id"]):
                raise Failure("invalid flow identifier")
            result = self.call(path + "/" + result["flow_id"], payload(step, values))
        if any(not step.get("optional") for step in steps):
            raise Failure("expected step missing")

    def registry(self):
        with connect("ws" + self.url[4:] + "/api/websocket", proxy=None,
                     open_timeout=self.remaining(), close_timeout=2, max_size=8 << 20) as ws:
            def receive():
                return json.loads(ws.recv(timeout=self.remaining()))

            if receive()["type"] != "auth_required":
                raise Failure("websocket handshake")
            ws.send(json.dumps({"type": "auth", "access_token": self.token}))
            if receive()["type"] != "auth_ok":
                raise Failure("websocket auth")
            ws.send(json.dumps({"id": 1, "type": "config/entity_registry/list"}))
            reply = receive()
            if not reply.get("success"):
                raise Failure("entity registry")
            return reply["result"]

    def check(self, spec, timeout):
        self.deadline = time.monotonic() + timeout
        self.configure(spec)
        expected = spec["expect"]
        path = "/api/config/config_entries/entry?domain=" + spec["domain"]
        while True:
            entries = self.call(path)
            if len(entries) > 1:
                raise Failure("ambiguous entry")
            if entries:
                entry = entries[0]
                if entry["state"] in ("setup_error", "failed_unload", "migration_error"):
                    raise Failure("entry setup failed")
                if entry["state"] == "loaded":
                    ids = {e["entity_id"] for e in self.registry()
                           if e.get("config_entry_id") == entry["entry_id"]
                           and not e.get("disabled_by")}
                    good = {s["entity_id"] for s in self.call("/api/states")
                            if s["entity_id"] in ids
                            and s["state"] not in ("unavailable", "unknown", "", None)}
                    if len(good) >= expected["min_entities"] and good.issuperset(expected["entity_ids"]):
                        return len(good), len(ids)
            time.sleep(min(2, self.remaining()))
