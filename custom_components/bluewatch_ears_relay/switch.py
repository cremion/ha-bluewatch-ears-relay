"""Pause sending, for example while guests are staying."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_PAUSED
from .entity import RelayEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the switch."""
    async_add_entities([SendingSwitch(entry, "sending")])


class SendingSwitch(RelayEntity, SwitchEntity):
    """On while what the proxies hear is sent. Off never catches up later."""

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        super().__init__(entry, key)
        self._entry = entry

    @property
    def is_on(self) -> bool:
        """Whether observations are sent."""
        return not self.relay.paused

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Send again, from now on."""
        self._set(paused=False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop sending."""
        self._set(paused=True)

    def _set(self, paused: bool) -> None:
        self.relay.pause(paused)
        # Kept with the entry, so that a restart never resumes by itself.
        self.hass.config_entries.async_update_entry(
            self._entry, options={**self._entry.options, CONF_PAUSED: paused}
        )
        self.async_write_ha_state()
