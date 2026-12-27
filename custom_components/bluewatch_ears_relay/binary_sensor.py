"""Whether BlueWatch is receiving what the proxies hear."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import RelayEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the connection sensor."""
    async_add_entities([ConnectedSensor(entry, "connected")])


class ConnectedSensor(RelayEntity, BinarySensorEntity):
    """On while deliveries to BlueWatch succeed."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        """The relay ignores a single failed delivery."""
        return self.relay.status.connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Why it is off."""
        return {"problem": self.relay.status.problem}
