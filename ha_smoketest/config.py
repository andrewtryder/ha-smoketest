"""Validate the entire plan before pulling images or contacting GitHub."""

import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from dotenv import dotenv_values

from .entity_diagnostics import ALIAS, SELECTOR, matching_ids

ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z_0-9]*)\}")
SECRET = re.compile(r"password|secret|token|api_key", re.I)
REPO = r"[A-Za-z0-9-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*"
NAME = r"[a-z][a-z0-9_]*"
TAG = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}"


class Invalid(Exception):
    """Only fixed diagnostic strings and validated field names are safe to print."""


class Missing(Exception):
    """A requested flow field needs an environment variable."""


class Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise Invalid("duplicate YAML key")
        return mapping


def check(condition, message):
    if not condition:
        raise Invalid(message)


def fields(value, allowed, section):
    check(isinstance(value, dict) and value.keys() <= set(allowed.split()),
          f"invalid or unsupported fields in {section}")


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def number(value):
    return type(value) is int and 1 <= value <= 3600


def validate_step(step, domain):
    check(isinstance(step, dict) and matches(NAME, step.get("step")), "invalid flow step")
    check(type(step.get("optional", False)) is bool, "optional must be a boolean")
    if "menu" in step:
        fields(step, "step optional menu", "menu")
        check(matches(NAME, step["menu"]), "invalid menu option")
    for key, value in step.items():
        check(matches(NAME, key) and type(value) in (bool, float, int, str),
              "flow fields must have simple names and scalar values")
        if SECRET.search(key) or (isinstance(value, str) and "${" in value):
            check(isinstance(value, str) and ENV.fullmatch(value),
                  f"{domain}.{key} requires an environment placeholder")
    if domain == "voipms" and step["step"] == "user":
        check(step.get("manage_webhook") is False, "voipms requires manage_webhook: false")


def local_path(value, base, field):
    check(isinstance(value, str) and value.strip() and "\0" not in value,
          f"invalid {field}")
    try:
        return base / Path(value).expanduser()
    except RuntimeError as exc:
        raise Invalid(f"cannot expand {field}") from exc


def load(path: Path, only=None, *, include_disabled=False, env_root=None):
    try:
        cfg = yaml.load(path.read_text(encoding="utf-8"), Loader=Loader)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise Invalid("cannot read config or invalid YAML") from exc
    return validate(cfg, path.resolve().parent, only, include_disabled=include_disabled, env_root=env_root)


def validate(cfg, base, only=None, *, include_disabled=False, env_root=None):
    """Normalize a fresh YAML or in-memory plan using the same rules."""
    fields(cfg, "version homeassistant runner integrations", "config")
    check(type(cfg.get("version")) is int and cfg["version"] == 1, "expected version: 1")
    ha = cfg.setdefault("homeassistant", {})
    fields(ha, "version timezone startup_timeout_seconds", "homeassistant")
    check(matches(TAG, ha.setdefault("version", "stable")), "invalid HA version")
    check(number(ha.setdefault("startup_timeout_seconds", 180)), "invalid startup timeout")
    try:
        ZoneInfo(ha.setdefault("timezone", "UTC"))
    except (ValueError, TypeError, ZoneInfoNotFoundError) as exc:
        raise Invalid("invalid timezone") from exc
    runner = cfg.setdefault("runner", {})
    fields(
        runner,
        "timeout_seconds fail_on_skipped results_dir env_root prometheus_file environment",
        "runner",
    )
    if env_root is not None:
        env_root = local_path(env_root, Path.cwd(), "--env-root")
    elif "env_root" in runner:
        env_root = local_path(runner["env_root"], base, "runner.env_root")
    if "prometheus_file" in runner:
        runner["prometheus_file"] = local_path(
            runner["prometheus_file"], base, "runner.prometheus_file"
        )
    if "environment" in runner:
        check(
            matches(r"[a-z0-9_-]{1,32}", runner["environment"]),
            "invalid runner.environment",
        )
    inferred = set()
    check(number(runner.setdefault("timeout_seconds", 180)), "invalid integration timeout")
    check(type(runner.setdefault("fail_on_skipped", True)) is bool, "invalid skip policy")
    check(isinstance(runner.setdefault("results_dir", "smoketest-results"), str)
          and runner["results_dir"], "invalid results_dir")
    items = cfg.get("integrations")
    check(isinstance(items, dict) and items, "expected a mapping of integrations")
    selected = {}
    domains = set()
    for repo, spec in items.items():
        check(matches(REPO, repo),
              "expected owner/repository")
        fields(spec, "domain enabled version setup flow_steps expect env_file local_path install_requirements modules", repo)
        domain = spec.get("domain")
        check(matches(NAME, domain) and domain not in domains, "invalid or duplicate domain")
        domains.add(domain)
        check(type(spec.get("enabled", True)) is bool, "enabled must be a boolean")
        check(spec.setdefault("setup", "flow") in ("flow", "install_only", "platform"), "unsupported setup")
        if spec["setup"] == "platform":
            spec.setdefault("install_requirements", True)
            modules = spec.setdefault("modules", [])
            check(isinstance(modules, list) and len(modules) <= 128
                  and all(matches(NAME, m) and len(m) <= 64 for m in modules)
                  and len(set(modules)) == len(modules), "invalid platform modules")
        else:
            check("modules" not in spec, "modules requires setup: platform")
        if "install_requirements" in spec:
            check(spec["setup"] != "flow" and type(spec["install_requirements"]) is bool,
                  "install_requirements must be a boolean on an install_only or platform entry")
        if "local_path" in spec:
            spec["local_path"] = local_path(spec["local_path"], base, "local_path")
        if spec.get("env_file") is False:
            del spec["env_file"]
        elif "env_file" in spec:
            spec["env_file"] = local_path(spec["env_file"], base, "env_file")
        elif env_root is not None and spec["setup"] == "flow":
            folder = repo.split("/")[1]
            check(folder.casefold() not in inferred,
                  "duplicate checkout name under env_root, specify env_file explicitly")
            inferred.add(folder.casefold())
            spec["env_file"] = env_root / folder / ".env"
            spec["_inferred_env"] = True
        check("local_path" not in spec or "version" not in spec,
              "choose local_path or a release version")
        check(matches(TAG, spec.setdefault("version", "latest")), "invalid release tag")
        steps = spec.setdefault("flow_steps", [])
        check(isinstance(steps, list), "expected list of steps")
        seen = set()
        for step in steps:
            validate_step(step, domain)
            check(step["step"] not in seen, "duplicate step")
            seen.add(step["step"])
        if spec["setup"] != "flow":
            check(not steps and "expect" not in spec, "module checks cannot test entities or flows")
        else:
            if domain == "voipms":
                check("user" in seen, "voipms needs an explicit user step")
            expect = spec.setdefault("expect", {})
            fields(expect, "min_entities entity_ids allow_unknown report_entities", "expect")
            check(number(expect.setdefault("min_entities", 1)), "invalid min_entities")
            ids = expect.setdefault("entity_ids", [])
            check(isinstance(ids, list) and all(matches(NAME + r"\.[a-z0-9_]+", x) for x in ids),
                  "invalid entity_ids")
            probes = expect.get("report_entities", {})
            check(isinstance(probes, dict) and len(probes) <= 16 and all(
                matches(ALIAS, alias) and matches(SELECTOR, selector)
                for alias, selector in probes.items()), "invalid report_entities")
            allowed = expect.get("allow_unknown", [])
            check(isinstance(allowed, list) and all(
                matches(SELECTOR, x) and not matching_ids(x, ids) for x in allowed
            ), "invalid or required allow_unknown entity")
        if (include_disabled or spec.get("enabled", True)) and (not only or repo == only):
            selected[repo] = spec
    check(selected, "no enabled integrations selected")
    cfg["integrations"] = selected
    return cfg


def variables(spec):
    """Return required and conditional placeholder names without reading any files."""
    required, conditional = set(), set()
    for step in spec["flow_steps"]:
        names = conditional if step.get("optional") else required
        for value in step.values():
            if isinstance(value, str) and (match := ENV.fullmatch(value)):
                names.add(match[1])
    return required, conditional - required


def environment(spec):
    """Resolve only this entry's names. Never export dotenv data to child processes."""
    required, conditional = variables(spec)
    names = required | conditional
    values = {key: os.environ[key] for key in names if key in os.environ}
    if "env_file" in spec and names - values.keys():
        try:
            path = spec["env_file"]
            if spec.get("_inferred_env"):
                check(not path.parent.is_symlink() and not path.is_symlink(),
                      "automatic env lookup cannot follow symlinks")
            if path.exists() and not path.is_file():
                raise Invalid("env_file must be a regular file")
            with path.open(encoding="utf-8-sig") as stream:
                local = dotenv_values(stream=stream, interpolate=False)
        except FileNotFoundError:
            local = {}
        except (OSError, UnicodeError) as exc:
            raise Invalid("cannot read env_file") from exc
        for key in names - values.keys():
            if local.get(key):
                values[key] = local[key]
    return values


def payload(step, values):
    """Only resolve variables when HA actually asks for this step."""
    if "menu" in step:
        return {"next_step_id": step["menu"]}
    result = {}
    for key, value in step.items():
        if key in ("step", "optional"):
            continue
        if isinstance(value, str) and (match := ENV.fullmatch(value)):
            value = values.get(match[1])
            if not value:
                raise Missing(match[1])
        result[key] = value
    return result
