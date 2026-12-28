"""The relay in the newest Home Assistant, to find a break before users do.

    pip install homeassistant
    pip install -r <(python3 tests/ha/newest.py --requirements)
    python3 tests/ha/newest.py

The pytest suite next to this file needs a test kit made for one Home Assistant version, and
that kit lags behind. This starts the parts of Home Assistant the relay uses by hand, with a
stand-in BlueWatch and no Bluetooth. It also fails if Home Assistant logs that the relay uses
something deprecated. Ends with "failures: 0".
"""

import asyncio
import inspect
import json
import logging
import shutil
import sys
import tempfile
import warnings
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

DOMAIN = "bluewatch_ears_relay"
ROOT = Path(__file__).resolve().parents[2]

if "--requirements" in sys.argv:
    # What the Home Assistant integrations imported below need, at this version's pins.
    components = Path(find_spec("homeassistant").origin).parent / "components"
    needed = set()
    for name in ("bluetooth", "usb", "hassio", "http", "websocket_api", "frontend"):
        manifest = json.loads((components / name / "manifest.json").read_text())
        needed.update(manifest.get("requirements", []))
    print("\n".join(sorted(r for r in needed if not r.startswith("home-assistant-frontend"))))
    sys.exit()

from aiohttp import web
from aiohttp.resolver import ThreadedResolver
from homeassistant import config_entries, loader
from homeassistant.const import __version__
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import (
    area_registry,
    category_registry,
    device_registry,
    entity_registry,
    floor_registry,
    frame,
    issue_registry,
    label_registry,
)

# A warning about the relay's own code is a failure. Home Assistant's own are not ours to fix.
warnings.filterwarnings("error", module=r"custom_components\.bluewatch_ears_relay")

failures = 0


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"  {detail}" if detail and not ok else ""))


class BlueWatch:
    """Answers like BlueWatch's ear API, for one ear."""

    status = None
    delivered = 0

    def refusal(self, request):
        if self.status:
            return web.json_response({"error": "forced"}, status=self.status)
        if request.headers.get("Authorization") != "Bearer bwear_a":
            return web.json_response({"error": "unknown ear token"}, status=401)
        return None

    async def hello(self, request):
        return self.refusal(request) or web.json_response(
            {"bluewatch": "2.1.1", "protocol": 1, "ear": {"id": 1, "name": "Test"}}
        )

    async def heard(self, request):
        if refusal := self.refusal(request):
            return refusal
        self.delivered += 1
        return web.json_response({"taken": 0, "skipped": 0})


class Reports(logging.Handler):
    """Collects Home Assistant's complaints about how the relay uses it."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.found = []

    def emit(self, record):
        text = record.getMessage()
        if "Detected" in text or "deprecated" in text:
            self.found.append(text)


async def until(condition):
    try:
        async with asyncio.timeout(10):
            while not condition():
                await asyncio.sleep(0.01)
    except TimeoutError:
        return False
    return True


async def start_home_assistant(config):
    hass = HomeAssistant(config)
    frame.async_setup(hass)
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    for registry in (area_registry, category_registry, device_registry, entity_registry,
                     floor_registry, issue_registry, label_registry):
        if hasattr(registry, "async_setup"):
            registry.async_setup(hass)
        loading = registry.async_load(hass)
        if inspect.isawaitable(loading):
            await loading
    hass.set_state(CoreState.running)
    return hass


async def scenario(hass, url, bluewatch):
    from habluetooth import BaseHaScanner

    from custom_components.bluewatch_ears_relay import relay

    for name in ("discovered_device_timestamps", "discovered_devices_and_advertisement_data"):
        check(f"scanners still offer {name}", hasattr(BaseHaScanner, name))
    check("bluetooth still lists the scanners", hasattr(relay.bluetooth, "async_current_scanners"))

    flows = hass.config_entries.flow
    with (
        patch.object(relay.bluetooth, "async_current_scanners", return_value=[]),
        patch.object(relay, "SEND_INTERVAL", 0.01),
        patch.object(relay, "MAX_RETRY_DELAY", 0.02),
    ):
        form = await flows.async_init(DOMAIN, context={"source": "user"})
        result = await flows.async_configure(form["flow_id"], {"url": url, "token": "bwear_a"})
        check("setup works", result["type"] == "create_entry", str(result.get("errors")))
        if result["type"] != "create_entry":
            return
        entry = result["result"]
        check("the relay delivers", await until(lambda: bluewatch.delivered > 1), str(entry.state))
        check("four entities", len(hass.states.async_all()) == 4)
        devices = device_registry.async_entries_for_config_entry(
            device_registry.async_get(hass), entry.entry_id
        )
        check("one device", len(devices) == 1)

        # The lookup of a proxy's area, with the relay's own device posing as a scanner.
        from custom_components.bluewatch_ears_relay import rooms

        registry = device_registry.async_get(hass)
        area = area_registry.async_get(hass).async_create("Kitchen")
        source = "AA:00:00:00:00:01"
        registry.async_update_device(
            devices[0].id, area_id=area.id,
            new_connections={(device_registry.CONNECTION_BLUETOOTH, source)},
        )
        with patch.object(hass.config_entries, "async_entries", return_value=[entry]):
            found = rooms.proxy_areas(hass)
        with patch.object(hass.config_entries, "async_entries", return_value=[entry]):
            names = rooms.proxy_names(hass)
        check("a proxy's name is found", list(names) == [source], str(names))
        check("a proxy's area is found", found == {source: "Kitchen"}, str(found))

        address = "C0:DE:00:00:00:01"
        sensor = registry.async_get_or_create(
            config_entry_id=entry.entry_id, name="Meter 0001", identifiers={(DOMAIN, "sensor")},
            connections={(device_registry.CONNECTION_BLUETOOTH, address)},
        )
        name = rooms.device_names(hass).get(address)
        check("a device's default name is found", name == "Meter 0001", str(name))
        registry.async_update_device(sensor.id, name_by_user="Garage sensor")
        name = rooms.device_names(hass).get(address)
        check("the name the user typed wins", name == "Garage sensor", str(name))

        def connection():
            return [s.state for s in hass.states.async_all("binary_sensor")]

        def asking():
            return list(entry.async_get_active_flows(hass, {"reauth"}))

        bluewatch.status = 401
        check("a refused token shows and asks for a new one",
              await until(lambda: connection() == ["off"] and asking()))
        bluewatch.status = None
        check("the relay recovers", await until(lambda: connection() == ["on"] and not asking()))

        form = await flows.async_init(
            DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        result = await flows.async_configure(form["flow_id"], {"url": url})
        check("reconfigure works", result.get("reason") == "reconfigure_successful", str(result))
        before = bluewatch.delivered
        check("and delivery goes on", await until(lambda: bluewatch.delivered > before + 1))
        check("unload works", await hass.config_entries.async_unload(entry.entry_id))


async def main():
    reports = Reports()
    logging.getLogger().addHandler(reports)
    bluewatch = BlueWatch()
    app = web.Application()
    app.router.add_get("/api/ears/v1/hello", bluewatch.hello)
    app.router.add_post("/api/ears/v1/heard", bluewatch.heard)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    url = "http://127.0.0.1:%d" % runner.addresses[0][1]

    async def no_dependencies(*args, **kwargs):
        return []

    with tempfile.TemporaryDirectory() as config:
        shutil.copytree(ROOT / "custom_components", Path(config) / "custom_components")
        sys.path.insert(0, config)
        hass = await start_home_assistant(config)
        with (
            patch("homeassistant.setup._async_process_dependencies", no_dependencies),
            patch("homeassistant.helpers.aiohttp_client._async_make_resolver",
                  lambda hass: ThreadedResolver()),
        ):
            await scenario(hass, url, bluewatch)
        await hass.async_stop(force=True)
    await runner.cleanup()
    check("Home Assistant has no complaints", not reports.found, "\n".join(reports.found))


print(f"Home Assistant {__version__}")
asyncio.run(main())
print(f"failures: {failures}")
sys.exit(1 if failures else 0)
