"""The last delivery, and how many proxies are reporting."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import RelayEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the two sensors."""
    async_add_entities(
        [LastDeliverySensor(entry, "last_delivery"), ReportingSensor(entry, "listeners_reporting")]
    )


class LastDeliverySensor(RelayEntity, SensorEntity):
    """When BlueWatch last accepted a delivery."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> datetime | None:
        """Refreshed every few minutes while all is well, exact once it stops."""
        return self.relay.status.last_delivery


class ReportingSensor(RelayEntity, SensorEntity):
    """How many proxies and adapters heard something recently."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> int:
        """Listeners that heard something in the last two minutes."""
        return len(self.relay.status.reporting)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Which ones."""
        return {
            "reporting": list(self.relay.status.reporting),
            "silent": list(self.relay.status.silent),
        }
