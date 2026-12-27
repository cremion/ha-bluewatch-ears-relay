"""Relay what Home Assistant's Bluetooth proxies hear to BlueWatch."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EarAuthError, EarClient, EarError
from .relay import Relay


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Check the connection, then start relaying."""
    client = EarClient(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN])
    try:
        await client.hello()
    except EarAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except EarError as err:
        raise ConfigEntryNotReady(str(err)) from err
    relay = Relay(hass, entry, client)
    entry.runtime_data = relay
    # Home Assistant cancels this task when the entry is unloaded.
    entry.async_create_background_task(hass, relay.run(), "bluewatch_ears_relay")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Nothing else to clean up."""
    return True
