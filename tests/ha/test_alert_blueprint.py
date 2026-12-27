"""The alert blueprint, run by a real Home Assistant with the clock moved by hand."""

import asyncio
import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant.core import CoreState
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

FOLDER = "blueprints/automation/bluewatch_ears_relay"
CONNECTION = "binary_sensor.ear_connection"
KITCHEN, ATTIC = "sensor.heard_kitchen", "sensor.heard_attic"


@pytest.fixture
async def alert(hass, freezer, tmp_path):
    """Sets up the automation. Returns (messages, wait, extra actions)."""
    hass.config.config_dir = str(tmp_path)
    shutil.copytree(Path(__file__).parents[2] / FOLDER, tmp_path / FOLDER)
    sent = async_mock_service(hass, "notify", "send_message")
    extra = async_mock_service(hass, "test", "extra")

    async def start(connection="on", proxies=(KITCHEN, ATTIC), notify=("notify.phone",)):
        hass.states.async_set(CONNECTION, connection)
        for proxy in (KITCHEN, ATTIC):
            hass.states.async_set(
                proxy, "5", {"friendly_name": f"Ear Devices heard by {proxy.split('_')[-1]}"}
            )
        assert await async_setup_component(hass, "automation", {"automation": {
            "alias": "alert",
            "use_blueprint": {"path": "bluewatch_ears_relay/alert.yaml", "input": {
                "connection": CONNECTION, "proxies": list(proxies), "minutes": 10,
                "notify": list(notify),
                "actions": [{"action": "test.extra", "data": {"text": "{{ title }}"}}],
            }},
        }})
        await hass.async_block_till_done()
        assert hass.states.get("automation.alert").state == "on"

    async def wait(minutes):
        # Not async_block_till_done(): it would wait for an automation that is itself waiting.
        await settle()
        freezer.tick(timedelta(minutes=minutes, seconds=1))
        async_fire_time_changed(hass, dt_util.utcnow())
        await settle()

    def titles():
        return [call.data["title"] for call in sent]

    start.sent, start.extra, start.wait, start.titles = sent, extra, wait, titles
    return start


async def settle():
    for _ in range(100):
        await asyncio.sleep(0)


async def test_connection_lost_and_back(hass, alert):
    await alert()
    hass.states.async_set(CONNECTION, "off", {"problem": "HTTP 500"})
    await alert.wait(5)
    assert not alert.sent
    await alert.wait(6)
    assert alert.titles() == ["BlueWatch is not receiving"]
    assert "HTTP 500" in alert.sent[0].data["message"]
    assert alert.sent[0].data["entity_id"] == ["notify.phone"]
    hass.states.async_set(CONNECTION, "on")
    await hass.async_block_till_done()
    assert alert.titles()[1:] == ["BlueWatch is receiving again"]
    assert [c.data["text"] for c in alert.extra] == alert.titles()


async def test_short_problems_are_ignored(hass, alert):
    await alert()
    for state in ("off", "unavailable"):
        hass.states.async_set(CONNECTION, state)
        hass.states.async_set(KITCHEN, "0")
        await alert.wait(4)
        hass.states.async_set(CONNECTION, "on")
        hass.states.async_set(KITCHEN, "7")
        await alert.wait(20)
    assert not alert.sent


async def test_each_silent_proxy_is_told_about(hass, alert):
    await alert()
    hass.states.async_set(KITCHEN, "0", hass.states.get(KITCHEN).attributes)
    await alert.wait(11)
    hass.states.async_set(ATTIC, "0", hass.states.get(ATTIC).attributes)
    await alert.wait(11)
    assert alert.titles() == ["Bluetooth proxy is silent"] * 2
    assert [c.data["message"].split()[0] for c in alert.sent] == ["kitchen", "attic"]
    hass.states.async_set(KITCHEN, "3", hass.states.get(KITCHEN).attributes)
    await hass.async_block_till_done()
    assert alert.sent[2].data["message"] == "kitchen is hearing devices again."
    hass.states.async_set(KITCHEN, "4", hass.states.get(KITCHEN).attributes)
    await alert.wait(11)
    assert len(alert.sent) == 3


async def test_unreachable_since_the_start(hass, alert):
    # Automations are loaded first and armed while Home Assistant starts.
    hass.set_state(CoreState.not_running)
    await alert(connection="unavailable")
    await hass.async_start()
    await alert.wait(11)
    assert alert.titles() == ["BlueWatch is not receiving"]
    hass.states.async_set(CONNECTION, "on")
    await hass.async_block_till_done()
    assert alert.titles()[1:] == ["BlueWatch is receiving again"]


async def test_only_the_connection_and_only_own_actions(hass, alert):
    await alert(proxies=(), notify=())
    hass.states.async_set(CONNECTION, "off")
    await alert.wait(11)
    assert not alert.sent and len(alert.extra) == 1


async def test_a_normal_start_says_nothing(hass, alert):
    hass.set_state(CoreState.not_running)
    await alert()
    await hass.async_start()
    await alert.wait(11)
    assert not alert.sent
