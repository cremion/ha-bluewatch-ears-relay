"""The relay inside a real Home Assistant, talking to a stand-in BlueWatch.

    pip install -r tests/ha/requirements.txt
    python3 -m pytest tests/ha

No Bluetooth hardware is needed: the list of scanners is empty.
"""

import asyncio
from unittest.mock import patch

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.bluewatch_ears_relay import relay

DOMAIN = "bluewatch_ears_relay"


class BlueWatch:
    """Answers like BlueWatch's ear API. Two ears; `status` forces an error."""

    def __init__(self):
        self.ears = {"bwear_a": 1, "bwear_b": 2}
        self.status = None
        self.delivered = 0

    def _refusal(self, request):
        if self.status:
            return web.json_response({"error": "forced"}, status=self.status)
        if request.headers.get("Authorization", "")[7:] not in self.ears:
            return web.json_response({"error": "unknown ear token"}, status=401)
        return None

    async def hello(self, request):
        ear = self.ears.get(request.headers.get("Authorization", "")[7:])
        return self._refusal(request) or web.json_response(
            {"protocol": 1, "ear": {"id": ear, "name": f"Ear {ear}"}}
        )

    async def heard(self, request):
        if refusal := self._refusal(request):
            return refusal
        self.delivered += 1
        return web.json_response({"taken": 0})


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
