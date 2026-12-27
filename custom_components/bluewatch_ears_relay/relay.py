"""Collects what every Bluetooth proxy hears and delivers it to BlueWatch.

Reads the per-scanner history that Home Assistant already keeps. A normal
Bluetooth callback only reports the best proxy for each device, which would
lose the "which room" information. Nothing is transmitted and no scan is
started or changed.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .api import EarAuthError, EarClient, EarError
from .const import (
    MAX_AGE_SECONDS,
    MAX_ITEMS_PER_POST,
    MAX_LISTENER_LEN,
    MAX_MAP_ENTRIES,
    MAX_NAME_LEN,
    MAX_RETRY_DELAY,
    MAX_UUIDS,
    SEND_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
_MAC_SUFFIX = re.compile(r"\s*\((?:[0-9A-F]{2}:){5}[0-9A-F]{2}\)$", re.IGNORECASE)


def listener_names(scanners: list[Any]) -> dict[str, str]:
    """Scanner source -> short readable name, unique among the scanners."""
    short = {s.source: _MAC_SUFFIX.sub("", s.name).strip() or s.source for s in scanners}
    used = list(short.values())
    return {
        source: name[:MAX_LISTENER_LEN]
        if used.count(name) == 1
        else f"{name[: MAX_LISTENER_LEN - 6]} {source[-5:]}"
        for source, name in short.items()
    }


def build_item(address: str, name: str | None, adv: Any, listener: str, at: float) -> dict[str, Any]:
    """One observation in BlueWatch's ear format."""
    item: dict[str, Any] = {"mac": address.upper(), "rssi": adv.rssi, "at": at, "by": listener}
    name = adv.local_name or name
    if name and name.replace("-", ":").upper() != address.upper():
        item["name"] = name[:MAX_NAME_LEN]
    if adv.tx_power is not None and adv.tx_power != -127:
        item["tx"] = adv.tx_power
    if adv.manufacturer_data:
        item["m"] = {
            str(k): bytes(v).hex()
            for k, v in list(adv.manufacturer_data.items())[:MAX_MAP_ENTRIES]
        }
    if adv.service_uuids:
        item["u"] = list(adv.service_uuids)[:MAX_UUIDS]
    if adv.service_data:
        item["s"] = {
            k: bytes(v).hex() for k, v in list(adv.service_data.items())[:MAX_MAP_ENTRIES]
        }
    return item


class Relay:
    """Sends new observations every few seconds."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: EarClient) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client
        # (scanner source, address) -> time of the last delivered observation
        self._delivered: dict[tuple[str, str], float] = {}
        self.accepted = 0
        self.failures = 0
        self.last_error: str | None = None
        self.listeners: list[str] = []

    @callback
    def collect(self) -> list[tuple[tuple[str, str], float, dict[str, Any]]]:
        """Everything heard since the last delivery, for each scanner."""
        mono, wall = time.monotonic(), time.time()
        scanners = bluetooth.async_current_scanners(self.hass)
        names = listener_names(scanners)
        self.listeners = sorted(names.values())
        found = []
        for scanner in scanners:
            heard_at = scanner.discovered_device_timestamps
            for address, (device, adv) in scanner.discovered_devices_and_advertisement_data.items():
                at = heard_at.get(address)
                if at is None or mono - at > MAX_AGE_SECONDS or adv.rssi <= -127:
                    continue
                key = (scanner.source, address)
                if key in self._delivered and self._delivered[key] >= at:
                    continue
                age = max(0.0, mono - at)
                found.append(
                    (key, at, build_item(address, device.name, adv, names[scanner.source], wall - age))
                )
        self._delivered = {
            k: at for k, at in self._delivered.items() if mono - at <= MAX_AGE_SECONDS
        }
        return found

    async def send_once(self) -> None:
        """Deliver what is new. Undelivered observations stay for next time."""
        found = self.collect()
        # An empty post still tells BlueWatch that this ear is alive.
        for start in range(0, max(len(found), 1), MAX_ITEMS_PER_POST):
            part = found[start : start + MAX_ITEMS_PER_POST]
            self.accepted += await self.client.heard([item for _, _, item in part])
            for key, at, _ in part:
                self._delivered[key] = at

    async def run(self) -> None:
        """Loop until the entry is unloaded."""
        while True:
            try:
                await self.send_once()
            except EarAuthError as err:
                self.last_error = str(err)
                _LOGGER.error("BlueWatch refused the ear token: %s", err)
                self.entry.async_start_reauth(self.hass)
                return
            except EarError as err:
                self.failures += 1
                self.last_error = str(err)
                if self.failures == 1:
                    _LOGGER.warning("Delivery to BlueWatch failed, will keep trying: %s", err)
            except Exception:  # keep the relay alive, but never silently
                self.failures += 1
                self.last_error = "unexpected error, see the log"
                if self.failures == 1:
                    _LOGGER.exception("Unexpected error while relaying to BlueWatch")
            else:
                if self.failures:
                    _LOGGER.warning("Delivery to BlueWatch works again")
                self.failures = 0
                self.last_error = None
            await asyncio.sleep(
                min(MAX_RETRY_DELAY, SEND_INTERVAL * 2 ** min(self.failures, 4))
            )
