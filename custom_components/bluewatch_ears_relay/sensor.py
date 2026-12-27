"""The last delivery, and how many proxies are reporting."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import RelayEntity

HEARD = "_devices_heard"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the two sensors of the relay, and one for each proxy as it becomes known."""
    relay = entry.runtime_data
    async_add_entities(
        [LastDeliverySensor(entry, "last_delivery"), ReportingSensor(entry, "listeners_reporting")]
    )
    relay.collect()  # to know the proxies

    # Forget proxies that were removed from Home Assistant or are left out now.
    registry = er.async_get(hass)
    wanted = {f"{entry.entry_id}_{source}{HEARD}" for source in relay.names}
    for old in er.async_entries_for_config_entry(registry, entry.entry_id):
        if old.unique_id.endswith(HEARD) and old.unique_id not in wanted:
            registry.async_remove(old.entity_id)

    added: set[str] = set()

    @callback
    def add_new() -> None:
        new = [source for source in relay.names if source not in added]
        added.update(new)
        if new:
            async_add_entities([HeardSensor(entry, source) for source in new])

    add_new()
    entry.async_on_unload(relay.subscribe(add_new))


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


class HeardSensor(RelayEntity, SensorEntity):
    """How many devices one proxy heard in the last two minutes. 0 when it is offline."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: ConfigEntry, source: str) -> None:
        super().__init__(entry, "devices_heard", source + HEARD)
        self._source = source
        self._attr_translation_placeholders = {"proxy": self.relay.names[source]}

    @property
    def native_value(self) -> int | None:
        """Refreshed every few minutes, and at once when it becomes 0 or stops being 0."""
        return self.relay.status.heard.get(self._source)
