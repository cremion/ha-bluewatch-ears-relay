"""The BlueWatch connection as a device."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_URL
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, EARS_PAGE


class RelayEntity(Entity):
    """Shows one value of the relay. The relay says when something changed."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, key: str, unique: str | None = None) -> None:
        self.relay = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{unique or key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            entry_type=DeviceEntryType.SERVICE,
            name=entry.title,
            manufacturer="BlueWatch",
            model="Ear",
            sw_version=self.relay.bluewatch_version,
            configuration_url=entry.data[CONF_URL] + EARS_PAGE,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the relay until the entity is removed."""
        self.async_on_remove(self.relay.subscribe(self.async_write_ha_state))
