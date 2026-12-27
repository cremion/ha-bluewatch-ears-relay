"""Which room each Bluetooth proxy is in, according to Home Assistant."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr


@callback
def proxy_areas(hass: HomeAssistant) -> dict[str, str]:
    """Scanner source -> area name, for every known proxy, also while it is offline."""
    devices = dr.async_get(hass)
    areas = ar.async_get(hass)
    found = {}
    for entry in hass.config_entries.async_entries("bluetooth"):
        for scanner in dr.async_entries_for_config_entry(devices, entry.entry_id):
            # The proxy itself comes first: Home Assistant copies its area to the scanner
            # only once, so the copy is out of date after the proxy moves.
            proxy = devices.async_get(scanner.via_device_id) if scanner.via_device_id else None
            area_id = (
                proxy and dr.async_get_effective_area_id(hass, proxy)
            ) or dr.async_get_effective_area_id(hass, scanner)
            area = areas.async_get_area(area_id) if area_id else None
            if area is None:
                continue
            for kind, source in scanner.connections:
                if kind == dr.CONNECTION_BLUETOOTH:
                    found[source.upper()] = area.name
    return found
