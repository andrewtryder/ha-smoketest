"""Sent as source to python3 inside disposable HA. Never starts an integration."""

import asyncio
import importlib
import json
from pathlib import Path
import sys


async def prepare(domain, requirements):
    from homeassistant.core import HomeAssistant
    from homeassistant.requirements import async_process_requirements

    hass = HomeAssistant("/config")
    await async_process_requirements(hass, domain, requirements, is_built_in=False)


def main(domain, mode):
    root = Path("custom_components") / domain
    package = f"custom_components.{domain}"
    current = "package"
    try:
        manifest = json.loads((root / "manifest.json").read_text())
        options = json.loads(mode) if mode.startswith("{") else None
        install = options["install"] if options else mode == "install"
        if install and manifest.get("requirements"):
            current = "requirements"
            asyncio.run(prepare(domain, manifest["requirements"]))

        current = "package"
        importlib.import_module(package)
        if options is None:
            return

        # Use the platform inventory of the actual HA version under test.
        from homeassistant.const import Platform

        modules = set(options["modules"])
        if manifest.get("config_flow") or (root / "config_flow.py").is_file():
            modules.add("config_flow")
        for platform in Platform:
            name = platform.value
            if (root / f"{name}.py").is_file() or (root / name / "__init__.py").is_file():
                modules.add(name)
        if not modules:
            current = "discovery"
            raise ValueError
        for current in sorted(modules):
            importlib.import_module(f"{package}.{current}")
        print(json.dumps(sorted(modules)))
    except BaseException as exc:
        # No exception text, stack traces, environment or entity values.
        missing = exc.name if isinstance(exc, ModuleNotFoundError) else None
        print(f"probe:{current}:{type(exc).__name__}" + (f":{missing}" if missing else ""))
        sys.exit(1)


if __name__ == "__main__":
    main(*sys.argv[1:])
