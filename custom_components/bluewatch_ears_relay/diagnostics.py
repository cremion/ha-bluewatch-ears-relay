"""Diagnostics download. Never contains the token."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant

from .const import (
    CONF_MIN_RSSI,
    CONF_ROOM_NAMES,
    CONF_SKIP_DEVICES,
    CONF_SKIP_PROXIES,
    SOFTWARE,
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """What the relay is doing right now."""
    relay = entry.runtime_data
    return {
        "relay": SOFTWARE,
        "bluewatch": entry.data[CONF_URL],
        "bluewatch_version": relay.bluewatch_version,
        "last_delivery": relay.last_delivery.isoformat() if relay.last_delivery else None,
        "devices_heard": {name: relay.heard[source] for source, name in relay.names.items()},
        "paused": relay.paused,
        "room_names": entry.options.get(CONF_ROOM_NAMES, False),
        "device_names": relay.send_names,
        "bluewatch_takes_device_names": relay.takes_names,
        # Counts only: the addresses are nobody else's business.
        "not_sent": {
            "proxies": len(entry.options.get(CONF_SKIP_PROXIES, ())),
            "devices": len(entry.options.get(CONF_SKIP_DEVICES, ())),
            "weaker_than": entry.options.get(CONF_MIN_RSSI),
        },
        "observations_accepted": relay.accepted,
        "observations_skipped": relay.skipped,
        "failures_in_a_row": relay.failures,
        "last_error": relay.last_error,
    }
