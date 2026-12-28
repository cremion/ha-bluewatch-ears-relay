"""Relay what Home Assistant's Bluetooth proxies hear to BlueWatch."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .api import EarAuthError, EarClient, EarError
from .const import DOMAIN
from .relay import Relay

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]


def _named_store(hass: HomeAssistant, entry: ConfigEntry) -> Store[list[str]]:
    """The addresses BlueWatch was given a name for, so that it can be told to forget them."""
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Check the connection, then start relaying."""
    # Entries made before 1.2.0 have no certificate setting: they always checked.
    session = async_get_clientsession(hass, entry.data.get(CONF_VERIFY_SSL, True))
    client = EarClient(session, entry.data[CONF_URL], entry.data[CONF_TOKEN])
    try:
        info = await client.hello()
    except EarAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except EarError as err:
        raise ConfigEntryNotReady(str(err)) from err
    store = _named_store(hass, entry)
    relay = Relay(hass, entry, client, info, store, await store.async_load() or ())
    entry.runtime_data = relay
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Home Assistant cancels this task when the entry is unloaded.
    entry.async_create_background_task(hass, relay.run(), "bluewatch_ears_relay")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove the entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Leave nothing behind."""
    await _named_store(hass, entry).async_remove()
