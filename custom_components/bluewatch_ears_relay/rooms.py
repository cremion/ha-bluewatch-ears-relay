"""What Home Assistant knows about the Bluetooth proxies, also while they are offline."""

from __future__ import annotations

from collections.abc import Iterator

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr


def _scanners(hass: HomeAssistant) -> Iterator[tuple[str, dr.DeviceEntry, ConfigEntry]]:
    """(source, scanner device, its Bluetooth entry) of every proxy and adapter that is set up."""
    devices = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(
        "bluetooth", include_ignore=False, include_disabled=False
    ):
        for scanner in dr.async_entries_for_config_entry(devices, entry.entry_id):
            for kind, source in scanner.connections:
                if kind == dr.CONNECTION_BLUETOOTH:
                    yield source.upper(), scanner, entry


@callback
def proxy_names(hass: HomeAssistant) -> dict[str, str]:
    """Scanner source -> the name the scanner has when it is online."""
    # The device of a remote proxy has the friendly name ("BLE Proxy Front"), the scanner
    # does not ("ble-proxy-front"). The entry's title was made from the scanner's name.
    return {
        source: (entry.title if "source_domain" in entry.data else scanner.name) or source
        for source, scanner, entry in _scanners(hass)
    }


@callback
def proxy_areas(hass: HomeAssistant) -> dict[str, str]:
    """Scanner source -> area name."""
    devices = dr.async_get(hass)
    areas = ar.async_get(hass)
    found = {}
    for source, scanner, _ in _scanners(hass):
        # The proxy itself comes first: Home Assistant copies its area to the scanner
        # only once, so the copy is out of date after the proxy moves.
        proxy = devices.async_get(scanner.via_device_id) if scanner.via_device_id else None
        area_id = (
            proxy and dr.async_get_effective_area_id(hass, proxy)
        ) or dr.async_get_effective_area_id(hass, scanner)
        if area_id and (area := areas.async_get_area(area_id)):
            found[source] = area.name
    return found
