"""What Home Assistant knows about the Bluetooth proxies, also while they are offline,
and what it calls the devices they hear."""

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


@callback
def device_names(hass: HomeAssistant) -> dict[str, str]:
    """Bluetooth address -> name in Home Assistant, for everything but proxies and adapters."""
    proxies = {source for source, _, _ in _scanners(hass)}
    registry = dr.async_get(hass)
    found: dict[str, str] = {}
    # By entry: Home Assistant 2026.12 warns about looping over registry.devices.values().
    for entry in hass.config_entries.async_entries():
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            name = " ".join((device.name_by_user or device.name or "").split())
            if not name:
                continue
            for kind, address in device.connections:
                address = address.upper()
                if kind != dr.CONNECTION_BLUETOOTH or address in proxies:
                    continue
                if name.replace("-", ":").upper() == address:
                    continue  # its address is no name
                # Should two devices share an address, a name the user typed wins.
                if device.name_by_user or address not in found:
                    found[address] = name
    return found
