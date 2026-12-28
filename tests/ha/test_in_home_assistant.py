"""The relay inside a real Home Assistant, talking to a stand-in BlueWatch.

    pip install -r tests/ha/requirements.txt
    python3 -m pytest tests/ha

No Bluetooth hardware is needed: the list of scanners is empty.
"""

import asyncio
import ssl
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.bluewatch_ears_relay import relay

DOMAIN = "bluewatch_ears_relay"


class BlueWatch:
    """Answers like BlueWatch's ear API. Two ears; `status` forces an error."""

    def __init__(self):
        self.ears = {"bwear_a": 1, "bwear_b": 2}
        self.status = None
        self.delivered = 0
        self.features = None
        self.items = []

    def _refusal(self, request):
        if self.status:
            return web.json_response({"error": "forced"}, status=self.status)
        if request.headers.get("Authorization", "")[7:] not in self.ears:
            return web.json_response({"error": "unknown ear token"}, status=401)
        return None

    async def hello(self, request):
        ear = self.ears.get(request.headers.get("Authorization", "")[7:])
        return self._refusal(request) or web.json_response(
            {"bluewatch": "2.1.1", "protocol": 1, "ear": {"id": ear, "name": f"Ear {ear}"}}
            | ({"features": self.features} if self.features else {})
        )

    async def heard(self, request):
        if refusal := self._refusal(request):
            return refusal
        self.delivered += 1
        self.items += (await request.json())["heard"]
        return web.json_response({"taken": 0, "skipped": 1})


async def until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.fixture(autouse=True)
def surroundings(enable_custom_integrations, socket_enabled):
    """No Bluetooth, and no waiting between deliveries."""
    with (
        patch("homeassistant.setup._async_process_dependencies", return_value=[]),
        patch.object(relay.bluetooth, "async_current_scanners", return_value=[]),
        patch.object(relay, "SEND_INTERVAL", 0.01),
        patch.object(relay, "MAX_RETRY_DELAY", 0.02),
    ):
        yield


@pytest.fixture
async def bluewatch():
    fake = BlueWatch()
    app = web.Application()
    app.router.add_get("/api/ears/v1/hello", fake.hello)
    app.router.add_post("/api/ears/v1/heard", fake.heard)
    app.router.add_get("/sub/api/ears/v1/hello", fake.hello)
    app.router.add_post("/sub/api/ears/v1/heard", fake.heard)
    server = TestServer(app)
    await server.start_server()
    fake.url = str(server.make_url("/")).rstrip("/")
    yield fake
    await server.close()


def add_entry(hass, bluewatch, token):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"url": bluewatch.url, "token": token},
        unique_id=f"{bluewatch.url}#{bluewatch.ears[token]}",
    )
    entry.add_to_hass(hass)
    return entry


async def submit(hass, bluewatch, token):
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(
        form["flow_id"], {"url": bluewatch.url, "token": token}
    )


async def test_setup_and_delivery(hass, bluewatch):
    result = await submit(hass, bluewatch, "bwear_a")
    assert result["type"] == "create_entry"
    assert result["title"] == "BlueWatch ear: Ear 1"
    await until(lambda: bluewatch.delivered > 1)
    assert (await submit(hass, bluewatch, "bwear_a"))["reason"] == "already_configured"


@pytest.mark.parametrize("token", ["bwear_unknown", "bwear_a\nbwear_a", "bwear a", "bwear_\u00e4", ""])
async def test_bad_token_is_refused_politely(hass, bluewatch, token):
    result = await submit(hass, bluewatch, token)
    assert result["errors"] == {"token": "invalid_auth"}


async def test_reconfigure_cannot_duplicate_an_ear(hass, bluewatch):
    add_entry(hass, bluewatch, "bwear_a")
    second = add_entry(hass, bluewatch, "bwear_b")
    form = await second.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"url": bluewatch.url, "token": "bwear_a"}
    )
    assert result["reason"] == "already_configured"
    assert second.data["token"] == "bwear_b"


@pytest.mark.parametrize("status", [401, 403, 429, 500])
async def test_delivery_resumes_after_an_error(hass, bluewatch, status):
    entry = add_entry(hass, bluewatch, "bwear_a")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: bluewatch.delivered)

    def asking():
        return list(entry.async_get_active_flows(hass, {SOURCE_REAUTH}))

    bluewatch.status = status
    await until(lambda: entry.runtime_data.failures > 2)
    await until(lambda: bool(asking()) == (status == 401))
    bluewatch.status = None
    before = bluewatch.delivered
    await until(lambda: bluewatch.delivered > before + 1)
    assert entry.runtime_data.failures == 0
    assert not asking()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_new_token_after_refusal(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: bluewatch.delivered)
    del bluewatch.ears["bwear_a"]
    await until(lambda: list(entry.async_get_active_flows(hass, {SOURCE_REAUTH})))
    flow = next(iter(entry.async_get_active_flows(hass, {SOURCE_REAUTH})))
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": bluewatch.url, "token": "bwear_b"}
    )
    assert result["reason"] == "reauth_successful"
    before = bluewatch.delivered
    await until(lambda: bluewatch.delivered > before + 1)


def state_of(hass, entry, key):
    entries = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    entity = next(e for e in entries if e.unique_id == f"{entry.entry_id}_{key}")
    return hass.states.get(entity.entity_id)


async def test_device_and_entities(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: state_of(hass, entry, "last_delivery").state != "unknown")
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert [(d.configuration_url, d.sw_version) for d in device] == [(f"{bluewatch.url}/ears", "2.1.1")]
    assert state_of(hass, entry, "connected").state == "on"
    assert state_of(hass, entry, "listeners_reporting").state == "0"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert state_of(hass, entry, "connected").state == "unavailable"


@pytest.mark.parametrize("status", [401, 403, 500])
async def test_connection_goes_off_and_comes_back(hass, bluewatch, status):
    entry = add_entry(hass, bluewatch, "bwear_a")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: bluewatch.delivered)
    bluewatch.status = status
    await until(lambda: state_of(hass, entry, "connected").state == "off")
    assert "forced" in state_of(hass, entry, "connected").attributes["problem"]
    bluewatch.status = None
    await until(lambda: state_of(hass, entry, "connected").state == "on")
    assert state_of(hass, entry, "connected").attributes["problem"] is None


async def test_one_failure_does_not_flap(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    seen = []
    hass.bus.async_listen("state_changed", lambda e: seen.append(e.data["new_state"].state))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: bluewatch.delivered)
    real, calls = entry.runtime_data.client.heard, []

    async def fail_once(items):
        calls.append(1)
        if len(calls) == 1:
            raise relay.EarError("one hiccup")
        return await real(items)

    entry.runtime_data.client.heard = fail_once
    await until(lambda: len(calls) > 3)
    await hass.async_block_till_done()
    assert "off" not in seen


async def test_reconfigure_keeps_the_saved_token(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    hass.config_entries.async_update_entry(entry, data={"url": "http://127.0.0.1:9", "token": "bwear_a"})
    form = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(form["flow_id"], {"url": bluewatch.url})
    assert result["reason"] == "reconfigure_successful"
    assert dict(entry.data) == {"url": bluewatch.url, "token": "bwear_a", "verify_ssl": True}
    await until(lambda: bluewatch.delivered)


async def test_reconfigure_keeps_a_token_typed_with_a_wrong_address(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    form = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"url": "ftp://nope", "token": "bwear_b"}
    )
    assert result["errors"] == {"url": "invalid_url"}
    token = next(k for k in result["data_schema"].schema if k == "token")
    assert token.description == {"suggested_value": "bwear_b"}


async def test_reauth_still_needs_a_token(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    form = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"url": bluewatch.url, "token": " "}
    )
    assert result["errors"] == {"token": "invalid_auth"}


@pytest.mark.parametrize(
    ("typed", "used"),
    [("/", ""), ("/sub/", "/sub"), ("/settings#ears", ""), ("/ears?hours=24", "")],
)
async def test_address_with_a_path(hass, bluewatch, typed, used):
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"url": bluewatch.url + typed, "token": "bwear_a"}
    )
    assert result["type"] == "create_entry"
    assert result["data"]["url"] == bluewatch.url + used
    await until(lambda: bluewatch.delivered)


async def test_one_ear_by_two_addresses_is_refused(hass, bluewatch):
    assert (await submit(hass, bluewatch, "bwear_a"))["type"] == "create_entry"
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"url": bluewatch.url + "/sub", "token": "bwear_a"}
    )
    assert result["reason"] == "already_configured"


async def test_self_signed_certificate(hass, bluewatch, tmp_path):
    trustme = pytest.importorskip("trustme")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    trustme.CA().issue_cert("127.0.0.1").configure_cert(context)
    app = web.Application()
    app.router.add_get("/api/ears/v1/hello", bluewatch.hello)
    app.router.add_post("/api/ears/v1/heard", bluewatch.heard)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=context).start()
    url = "https://127.0.0.1:%d" % runner.addresses[0][1]
    # The refused handshake below is an error for this server. That is expected.
    handler = hass.loop.get_exception_handler()
    hass.loop.set_exception_handler(lambda loop, context: None)
    try:
        form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {"url": url, "token": "bwear_a"}
        )
        assert result["errors"] == {"url": "certificate"}
        await asyncio.sleep(0.1)
        hass.loop.set_exception_handler(handler)
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {"url": url, "token": "bwear_a", "verify_ssl": False}
        )
        assert result["type"] == "create_entry"
        await until(lambda: bluewatch.delivered)
        assert await hass.config_entries.async_unload(result["result"].entry_id)
    finally:
        await runner.cleanup()


async def test_options(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    proxy = SimpleNamespace(
        source="AA:00:00:00:00:01", name="proxy-kitchen", discovered_device_timestamps={},
        discovered_devices_and_advertisement_data={},
    )
    with patch.object(relay.bluetooth, "async_current_scanners", return_value=[proxy]):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await until(lambda: entry.runtime_data.listeners == ["proxy-kitchen"])
        form = await hass.config_entries.options.async_init(entry.entry_id)
        choice = {"skip_proxies": [proxy.source], "skip_devices": ["not an address"], "min_rssi": -85}
        result = await hass.config_entries.options.async_configure(form["flow_id"], choice)
        assert result["errors"] == {"skip_devices": "invalid_address"}
        choice["skip_devices"] = [" c0-de-00-00-00-01 ", "C0:DE:00:00:00:01"]
        first = entry.runtime_data
        result = await hass.config_entries.options.async_configure(form["flow_id"], choice)
        assert result["type"] == "create_entry"
        assert dict(entry.options) == {
            "skip_proxies": [proxy.source], "skip_devices": ["C0:DE:00:00:00:01"], "min_rssi": -85,
            "room_names": False, "device_names": False,
        }
        await until(lambda: entry.state is ConfigEntryState.LOADED and entry.runtime_data is not first)
        await until(lambda: entry.runtime_data.last_delivery)
        assert entry.runtime_data.listeners == []
    # The proxy is offline now: the choice can still be seen and undone.
    form = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"skip_proxies": [proxy.source], "skip_devices": []}
    )
    assert dict(entry.options) == {
        "skip_proxies": [proxy.source], "skip_devices": [], "room_names": False,
        "device_names": False,
    }


async def test_diagnostics_hold_no_token_or_addresses(hass, bluewatch):
    from custom_components.bluewatch_ears_relay import diagnostics

    entry = add_entry(hass, bluewatch, "bwear_a")
    hass.config_entries.async_update_entry(entry, options={"skip_devices": ["C0:DE:00:00:00:01"]})
    proxy = SimpleNamespace(
        source="AA:00:00:00:00:01", name="proxy-empty", discovered_device_timestamps={},
        discovered_devices_and_advertisement_data={},
    )
    with patch.object(relay.bluetooth, "async_current_scanners", return_value=[proxy]):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await until(lambda: entry.runtime_data.last_delivery)
    found = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    assert found["bluewatch_version"] == "2.1.1"
    assert found["devices_heard"] == {"proxy-empty": 0}
    assert found["paused"] is False
    assert found["observations_skipped"] > 0
    assert found["last_delivery"]
    assert found["not_sent"] == {"proxies": 0, "devices": 1, "weaker_than": None}
    assert "bwear_a" not in str(found) and "C0:DE" not in str(found)


async def test_room_names(hass, bluewatch):
    """An ESPHome proxy: one device for the board, one for its scanner."""
    source = "AA:00:00:00:00:01"
    esphome = MockConfigEntry(domain="esphome")
    esphome.add_to_hass(hass)
    scanner_entry = MockConfigEntry(domain="bluetooth")
    scanner_entry.add_to_hass(hass)
    devices, areas = dr.async_get(hass), ar.async_get(hass)
    board = devices.async_get_or_create(
        config_entry_id=esphome.entry_id, connections={(dr.CONNECTION_NETWORK_MAC, source)}
    )
    scanner = devices.async_get_or_create(
        config_entry_id=scanner_entry.entry_id, connections={(dr.CONNECTION_BLUETOOTH, source)}
    )
    devices.async_update_device(scanner.id, via_device_id=board.id)
    proxy = SimpleNamespace(
        source=source, name="proxy-1", discovered_device_timestamps={},
        discovered_devices_and_advertisement_data={},
    )
    entry = add_entry(hass, bluewatch, "bwear_a")
    with patch.object(relay.bluetooth, "async_current_scanners", return_value=[proxy]):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await until(lambda: entry.runtime_data.listeners == ["proxy-1"])
        form = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(form["flow_id"], {"room_names": True})
        await until(lambda: entry.state is ConfigEntryState.LOADED)
        await until(lambda: entry.runtime_data.listeners == ["proxy-1"])
        kitchen, attic = areas.async_create("Kitchen"), areas.async_create("Attic")
        devices.async_update_device(scanner.id, area_id=kitchen.id)
        await until(lambda: entry.runtime_data.listeners == ["Kitchen"])
        # The board was moved. The scanner still has the old area.
        devices.async_update_device(board.id, area_id=attic.id)
        await until(lambda: entry.runtime_data.listeners == ["Attic"])


@pytest.mark.parametrize("features", [None, ["label"]])
async def test_device_names(hass, bluewatch, hass_storage, features):
    """Names from the device registry go to a BlueWatch that takes them, and are cleared again."""
    bluewatch.features = features
    source, sensor, plain = "AA:00:00:00:00:01", "C0:DE:00:00:00:01", "C0:DE:00:00:00:02"
    add_proxy(hass, source, "proxy-hall")
    other = MockConfigEntry(domain="switchbot")
    other.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=other.entry_id, name="Meter 0001",
        connections={(dr.CONNECTION_BLUETOOTH, sensor.lower())},
    )
    devices.async_get_or_create(     # not over Bluetooth: no business of ours
        config_entry_id=other.entry_id, name="Router", connections={(dr.CONNECTION_NETWORK_MAC, plain)}
    )

    def heard():
        """Everything heard just now, the proxy itself included."""
        at = time.monotonic()
        adv = SimpleNamespace(rssi=-60, local_name="WoSensorTH", tx_power=None, manufacturer_data={},
                              service_uuids=[], service_data={})
        macs = (sensor, plain, source)
        return [SimpleNamespace(
            source=source, name=f"proxy-hall ({source})", discovered_device_timestamps=dict.fromkeys(macs, at),
            discovered_devices_and_advertisement_data={m: (SimpleNamespace(name=None), adv) for m in macs},
        )]

    async def sent():
        """{address: label} in the deliveries that start from now on."""
        start = bluewatch.delivered
        await until(lambda: bluewatch.delivered > start + 1)
        bluewatch.items.clear()
        start = bluewatch.delivered
        await until(lambda: bluewatch.delivered > start + 1)
        assert {i["mac"] for i in bluewatch.items} == {sensor, plain, source}
        assert {i["name"] for i in bluewatch.items} == {"WoSensorTH"}
        return {i["mac"]: i["label"] for i in bluewatch.items if "label" in i}

    async def option(on):
        form = await hass.config_entries.options.async_init(entry.entry_id)
        first = entry.runtime_data
        await hass.config_entries.options.async_configure(form["flow_id"], {"device_names": on})
        await until(lambda: entry.state is ConfigEntryState.LOADED and entry.runtime_data is not first)

    entry = add_entry(hass, bluewatch, "bwear_a")
    with patch.object(relay.bluetooth, "async_current_scanners", side_effect=lambda hass: heard()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert await sent() == {}
        await option(on=True)
        assert await sent() == ({sensor: "Meter 0001"} if features else {})
        devices.async_update_device(device.id, name_by_user=" Garage  sensor ")
        assert await sent() == ({sensor: "Garage sensor"} if features else {})
        bluewatch.items.clear()
        await option(on=False)
        await until(lambda: len(bluewatch.items) > 6)
        cleared = [i["mac"] for i in bluewatch.items if i.get("label") == ""]
        assert cleared == ([sensor] if features else [])
        assert await sent() == {}
    key = f"{DOMAIN}.{entry.entry_id}"
    assert (key in hass_storage) == bool(features)
    assert await hass.config_entries.async_remove(entry.entry_id)
    assert key not in hass_storage


async def test_names_switch_is_greyed_out(hass, bluewatch):
    """Only while BlueWatch can't use it, and never when it is on."""
    entry = add_entry(hass, bluewatch, "bwear_a")

    async def open_screen():
        form = await hass.config_entries.options.async_init(entry.entry_id)
        locked = {
            key.schema for key, selector in form["data_schema"].schema.items()
            if selector.config.get("read_only")
        }
        assert locked <= {"device_names"}
        return form["flow_id"], bool(locked)

    async def submit_screen(flow_id, choice):
        first = entry.runtime_data
        await hass.config_entries.options.async_configure(flow_id, choice)
        await until(lambda: entry.state is ConfigEntryState.LOADED and entry.runtime_data is not first)

    assert await hass.config_entries.async_setup(entry.entry_id)
    flow_id, locked = await open_screen()
    assert locked
    # Home Assistant leaves a greyed-out field out of what it submits.
    await submit_screen(flow_id, {"room_names": True})
    assert entry.options["room_names"] and entry.options["device_names"] is False

    bluewatch.features = ["label"]      # updated while Home Assistant kept running
    flow_id, locked = await open_screen()
    assert not locked
    bluewatch.status = 500              # can't be asked: the last answer counts
    assert not (await open_screen())[1]
    bluewatch.status = None

    await submit_screen(flow_id, {"device_names": True})
    bluewatch.features = None           # back to an older version: it can still be turned off
    flow_id, locked = await open_screen()
    assert not locked
    await submit_screen(flow_id, {"device_names": False})
    assert (await open_screen())[1]

    # Not connected: nobody knows, so nothing is greyed out.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not (await open_screen())[1]


async def test_options_screen_does_not_wait_long(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    assert await hass.config_entries.async_setup(entry.entry_id)

    async def never():
        await asyncio.sleep(60)

    with (
        patch.object(entry.runtime_data.client, "hello", never),
        patch.object(relay, "ASK_TIMEOUT", 0.01),
    ):
        async with asyncio.timeout(2):
            form = await hass.config_entries.options.async_init(entry.entry_id)
    assert form["type"] == "form"


def add_proxy(hass, source, name):
    """What Home Assistant remembers of a proxy, also while it is offline."""
    entry = MockConfigEntry(domain="bluetooth", unique_id=source)
    entry.add_to_hass(hass)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, name=f"{name} ({source})",
        connections={(dr.CONNECTION_BLUETOOTH, source)},
    )
    return entry


async def test_offline_proxies_have_a_count(hass, bluewatch):
    add_proxy(hass, "AA:00:00:00:00:01", "proxy-hall")
    entry = add_entry(hass, bluewatch, "bwear_a")
    assert await hass.config_entries.async_setup(entry.entry_id)
    key = "AA:00:00:00:00:01_devices_heard"
    await until(lambda: state_of(hass, entry, key).state == "0")
    assert state_of(hass, entry, key).name.endswith("Devices heard by proxy-hall")
    assert state_of(hass, entry, "listeners_reporting").attributes["silent"] == ["proxy-hall"]

    # A proxy that is added later gets its own entity, without a restart.
    second = add_proxy(hass, "AA:00:00:00:00:02", "proxy-attic")
    await until(lambda: len(hass.states.async_all("sensor")) == 4)

    # One that is removed from Home Assistant is gone after the next start.
    await hass.config_entries.async_remove(second.entry_id)
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert len(er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)) == 5


async def test_a_proxy_has_one_name_online_and_offline(hass, bluewatch):
    """As ESPHome does it: friendly name on the device, device name on the scanner."""
    source = "AA:00:00:00:00:01"
    proxy = MockConfigEntry(
        domain="bluetooth", unique_id=source, title=f"ble-proxy-front ({source})",
        data={"source_domain": "esphome"},
    )
    proxy.add_to_hass(hass)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=proxy.entry_id, name=f"BLE Proxy Front ({source})",
        connections={(dr.CONNECTION_BLUETOOTH, source)},
    )
    scanner = SimpleNamespace(
        source=source, name=f"ble-proxy-front ({source})", discovered_device_timestamps={},
        discovered_devices_and_advertisement_data={},
    )
    entry = add_entry(hass, bluewatch, "bwear_a")
    key, seen = f"{source}_devices_heard", set()
    for online in ([], [scanner]):
        with patch.object(relay.bluetooth, "async_current_scanners", return_value=online):
            if entry.state is ConfigEntryState.LOADED:
                assert await hass.config_entries.async_reload(entry.entry_id)
            else:
                assert await hass.config_entries.async_setup(entry.entry_id)
            assert entry.runtime_data.listeners == ["ble-proxy-front"]
            state = state_of(hass, entry, key)
            seen.add((state.entity_id, state.name))
    assert len(seen) == 1


async def test_pause_survives_restart_and_options(hass, bluewatch):
    entry = add_entry(hass, bluewatch, "bwear_a")
    assert await hass.config_entries.async_setup(entry.entry_id)
    switch = state_of(hass, entry, "sending")
    assert switch.state == "on"
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": switch.entity_id}, blocking=True
    )
    assert state_of(hass, entry, "sending").state == "off"
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert state_of(hass, entry, "sending").state == "off"
    form = await hass.config_entries.options.async_init(entry.entry_id)
    first = entry.runtime_data
    await hass.config_entries.options.async_configure(form["flow_id"], {"min_rssi": -80})
    await until(lambda: entry.state is ConfigEntryState.LOADED and entry.runtime_data is not first)
    assert entry.runtime_data.paused
    # Paused is not disconnected.
    before = bluewatch.delivered
    await until(lambda: bluewatch.delivered > before + 1)
    assert state_of(hass, entry, "connected").state == "on"
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch.entity_id}, blocking=True
    )
    assert not entry.runtime_data.paused and not entry.options["paused"]
