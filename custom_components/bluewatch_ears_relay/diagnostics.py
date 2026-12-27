"""Diagnostics download. Never contains the token."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """What the relay is doing right now."""
    relay = entry.runtime_data
    return {
        "bluewatch": entry.data[CONF_URL],
        "listeners": relay.listeners,
        "observations_accepted": relay.accepted,
        "failures_in_a_row": relay.failures,
        "last_error": relay.last_error,
    }
