"""Collects what every Bluetooth proxy hears and delivers it to BlueWatch.

Reads the per-scanner history that Home Assistant already keeps. A normal
Bluetooth callback only reports the best proxy for each device, which would
lose the "which room" information. Nothing is transmitted and no scan is
started or changed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .api import EarAuthError, EarClient, EarError, EarPausedError
from .const import (
    ASK_AGAIN_SECONDS,
    ASK_TIMEOUT,
    CONF_DEVICE_NAMES,
    CONF_MIN_RSSI,
    CONF_PAUSED,
    CONF_ROOM_NAMES,
    CONF_SKIP_DEVICES,
    CONF_SKIP_PROXIES,
    FAILURES_BEFORE_DISCONNECTED,
    FEATURE_NAMES,
    MAX_AGE_SECONDS,
    MAX_BYTES_PER_POST,
    MAX_ITEMS_PER_POST,
    MAX_LISTENER_LEN,
    MAX_MAP_ENTRIES,
    MAX_NAME_LEN,
    MAX_RETRY_DELAY,
    MAX_UUIDS,
    SEND_INTERVAL,
    SHOW_ROUTINE_EVERY_SECONDS,
    SILENT_AFTER_SECONDS,
)
from .rooms import device_names, proxy_areas, proxy_names

_LOGGER = logging.getLogger(__name__)
_MAC_SUFFIX = re.compile(r"\s*\((?:[0-9A-F]{2}:){5}[0-9A-F]{2}\)$", re.IGNORECASE)


def listener_names(scanners: list[Any]) -> dict[str, str]:
    """Scanner source -> short readable name, unique among the scanners."""
    short = {s.source: _MAC_SUFFIX.sub("", s.name).strip() or s.source for s in scanners}
    # Compare them as they are sent: long names can differ only past the limit.
    used = [name[:MAX_LISTENER_LEN] for name in short.values()]
    return {
        source: name[:MAX_LISTENER_LEN]
        if used.count(name[:MAX_LISTENER_LEN]) == 1
        else f"{name[: MAX_LISTENER_LEN - 6]} {source[-5:]}"
        for source, name in short.items()
    }


def with_offline(scanners: list[Any], known: dict[str, str]) -> list[Any]:
    """The scanners, plus a stand-in for each known one that is offline: Home
    Assistant drops a proxy from its list as soon as the connection is lost."""
    online = {scanner.source.upper() for scanner in scanners}
    return scanners + [
        SimpleNamespace(source=source, name=name)
        for source, name in known.items()
        if source not in online
    ]


def use_rooms(names: dict[str, str], areas: dict[str, str]) -> dict[str, str]:
    """Names by room. `areas` holds offline proxies too: whether a room is shared
    must not depend on who is online, or listeners would change their names."""
    in_room = Counter(areas.values())
    rooms = {}
    for source, name in names.items():
        area = areas.get(source.upper())
        if area:
            name = area if in_room[area] == 1 else f"{area} ({name})"
        rooms[source] = name[:MAX_LISTENER_LEN]
    used = Counter(rooms.values())
    return {
        source: name if used[name] == 1 else f"{name[: MAX_LISTENER_LEN - 6]} {source[-5:]}"
        for source, name in rooms.items()
    }


def build_item(address: str, name: str | None, adv: Any, listener: str, at: float) -> dict[str, Any]:
    """One observation in BlueWatch's ear format."""
    item: dict[str, Any] = {"mac": address.upper(), "rssi": adv.rssi, "at": at, "by": listener}
    name = adv.local_name or name
    if name and name.replace("-", ":").upper() != address.upper():
        item["name"] = name[:MAX_NAME_LEN]
    if adv.tx_power is not None and adv.tx_power != -127:
        item["tx"] = adv.tx_power
    # Home Assistant adds newly seen entries at the end and keeps the old ones,
    # so the last entries are the current ones.
    if adv.manufacturer_data:
        item["m"] = {
            str(k): bytes(v).hex()
            for k, v in list(adv.manufacturer_data.items())[-MAX_MAP_ENTRIES:]
        }
    if adv.service_uuids:
        item["u"] = list(adv.service_uuids)[:MAX_UUIDS]
    if adv.service_data:
        item["s"] = {
            k: bytes(v).hex() for k, v in list(adv.service_data.items())[-MAX_MAP_ENTRIES:]
        }
    return item


def split_batch(found: list[Any]) -> list[list[Any]]:
    """Parts that stay within BlueWatch's limits. Always at least one part:
    an empty post still tells BlueWatch that this ear is alive."""
    parts: list[list[Any]] = [[]]
    size = 0
    for entry in found:
        length = len(json.dumps(entry[2])) + 2
        if parts[-1] and (
            len(parts[-1]) >= MAX_ITEMS_PER_POST or size + length > MAX_BYTES_PER_POST
        ):
            parts.append([])
            size = 0
        parts[-1].append(entry)
        size += length
    return parts


@dataclass(frozen=True)
class Status:
    """What the entities show. Changes only when there is something new to show."""

    connected: bool = True  # setup has just checked the connection
    problem: str | None = None
    last_delivery: datetime | None = None
    reporting: tuple[str, ...] = ()
    silent: tuple[str, ...] = ()
    heard: dict[str, int] = field(default_factory=dict)


class Relay:
    """Sends new observations every few seconds."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: EarClient,
                 info: dict[str, Any] | None = None, store: Store[list[str]] | None = None,
                 named: Iterable[str] = ()) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client
        options = entry.options if entry else {}
        self._skip_proxies = frozenset(options.get(CONF_SKIP_PROXIES, ()))
        self._skip_devices = frozenset(options.get(CONF_SKIP_DEVICES, ()))
        self._room_names: bool = options.get(CONF_ROOM_NAMES, False)
        self._min_rssi: float = options.get(CONF_MIN_RSSI, -126)  # -127 means no reading
        self.send_names: bool = options.get(CONF_DEVICE_NAMES, False)
        # Addresses BlueWatch may hold a name for. Kept on disk: they must be cleared
        # once the option is off or a device has no name anymore.
        self._named = set(named)
        self._store = store
        # (scanner source, address) -> time of the last delivered observation
        self._delivered: dict[tuple[str, str], float] = {}
        self.accepted = 0
        self.skipped = 0  # BlueWatch found these invalid, too old or in the future
        self.failures = 0
        self.last_error: str | None = None
        self.listeners: list[str] = []
        self.reporting: list[str] = []
        # Scanner source -> name, and how many devices it heard recently
        self.names: dict[str, str] = {}
        self.heard: dict[str, int] = {}
        self._heard_shown = 0.0
        self.paused: bool = options.get(CONF_PAUSED, False)
        self.bluewatch_version: str | None = None
        self.takes_names = False
        self._learn(info or {})
        self.last_delivery: datetime | None = None
        self.status = Status()
        self._subscribers: list[Callable[[], None]] = []

    @callback
    def _learn(self, info: dict[str, Any]) -> None:
        """What BlueWatch says about itself."""
        self._asked = time.monotonic()
        self.bluewatch_version = info.get("bluewatch")
        features = info.get("features")
        self.takes_names = isinstance(features, list) and FEATURE_NAMES in features

    async def ask(self) -> bool:
        """Whether BlueWatch takes names, as of now. Its last answer if it can't be reached."""
        try:
            async with asyncio.timeout(ASK_TIMEOUT):
                self._learn(await self.client.hello())
        except (EarError, TimeoutError) as err:
            _LOGGER.debug("Could not ask BlueWatch what it supports: %s", err)
        return self.takes_names

    @callback
    def _add_names(self, items: list[dict[str, Any]]) -> None:
        """Add Home Assistant's names. "" makes BlueWatch forget one it was given."""
        if not self.takes_names or not (self.send_names or self._named):
            return
        names = device_names(self.hass) if self.send_names else {}
        for item in items:
            if name := names.get(item["mac"]):
                item["label"] = name[:MAX_NAME_LEN].rstrip()
            elif item["mac"] in self._named:
                item["label"] = ""

    async def _remember(self, named: set[str]) -> None:
        if named != self._named:
            self._named = named
            if self._store:
                await self._store.async_save(sorted(named))

    @callback
    def subscribe(self, update: Callable[[], None]) -> Callable[[], None]:
        """Call `update` when the status changes. Returns how to stop."""
        self._subscribers.append(update)
        return lambda: self._subscribers.remove(update)

    @callback
    def _show(self, connected: bool) -> None:
        """Publish the status, if it differs from what is shown."""
        shown = self.status
        last = self.last_delivery
        if (
            connected
            and shown.connected
            and last
            and shown.last_delivery
            and (last - shown.last_delivery).total_seconds() < SHOW_ROUTINE_EVERY_SECONDS
        ):
            last = shown.last_delivery
        # A count changes all the time. Show it now and then, but at once if a proxy
        # appears, goes silent or comes back.
        mono = time.monotonic()
        heard = self.heard
        if (
            {s: bool(n) for s, n in heard.items()} == {s: bool(n) for s, n in shown.heard.items()}
            and mono - self._heard_shown < SHOW_ROUTINE_EVERY_SECONDS
        ):
            heard = shown.heard
        else:
            self._heard_shown = mono
        status = replace(
            shown,
            connected=connected,
            problem=None if connected else self.last_error,
            last_delivery=last,
            reporting=tuple(self.reporting),
            silent=tuple(name for name in self.listeners if name not in self.reporting),
            heard=heard,
        )
        if status != shown:
            self.status = status
            for update in list(self._subscribers):
                update()

    @callback
    def pause(self, paused: bool) -> None:
        """Stop or resume sending. What was heard in between is never sent."""
        self._drop()
        self.paused = paused

    @callback
    def _drop(self) -> None:
        """Treat everything heard until now as delivered."""
        for key, at, _ in self.collect():
            self._delivered[key] = at

    @callback
    def collect(self) -> list[tuple[tuple[str, str], float, dict[str, Any]]]:
        """Everything heard since the last delivery, for each scanner."""
        mono, wall = time.monotonic(), time.time()
        scanners = bluetooth.async_current_scanners(self.hass)
        everyone = with_offline(scanners, proxy_names(self.hass))
        names = listener_names(everyone)
        if self._room_names:
            names = use_rooms(names, proxy_areas(self.hass))
        # Named before any are left out, so a choice never renames the others.
        scanners = [s for s in scanners if s.source not in self._skip_proxies]
        self.names = {
            s.source: names[s.source] for s in everyone if s.source not in self._skip_proxies
        }
        self.listeners = sorted(self.names.values())
        self.heard = dict.fromkeys(self.names, 0)
        found = []
        reporting = []
        for scanner in scanners:
            heard_at = scanner.discovered_device_timestamps
            self.heard[scanner.source] = sum(
                mono - at <= SILENT_AFTER_SECONDS for at in heard_at.values()
            )
            if self.heard[scanner.source]:
                reporting.append(names[scanner.source])
            for address, (device, adv) in scanner.discovered_devices_and_advertisement_data.items():
                at = heard_at.get(address)
                if at is None or mono - at > MAX_AGE_SECONDS or adv.rssi < self._min_rssi:
                    continue
                if address.upper() in self._skip_devices:
                    continue
                key = (scanner.source, address)
                if key in self._delivered and self._delivered[key] >= at:
                    continue
                age = max(0.0, mono - at)
                found.append(
                    (key, at, build_item(address, device.name, adv, names[scanner.source], wall - age))
                )
        self.reporting = sorted(reporting)
        self._delivered = {
            k: at for k, at in self._delivered.items() if mono - at <= MAX_AGE_SECONDS
        }
        return found

    async def send_once(self) -> None:
        """Deliver what is new. Undelivered observations stay for next time."""
        if (
            self.send_names
            and not self.takes_names
            and time.monotonic() - self._asked > ASK_AGAIN_SECONDS
        ):
            self._asked = time.monotonic()
            self._learn(await self.client.hello())
        if self.paused:
            self._drop()
        # While paused, an empty post still shows that the connection works.
        found = [] if self.paused else self.collect()
        items = [item for _, _, item in found]
        self._add_names(items)
        # Noted before sending: a delivery can arrive although its answer is lost.
        await self._remember(self._named | {i["mac"] for i in items if i.get("label")})
        for part in split_batch(found):
            if self.paused and part:
                break
            accepted, skipped = await self.client.heard([item for _, _, item in part])
            self.accepted += accepted
            self.skipped += skipped
            for key, at, _ in part:
                self._delivered[key] = at
            self.last_delivery = datetime.now(UTC)
            await self._remember(self._named - {i["mac"] for _, _, i in part if i.get("label") == ""})

    def _close_reauth(self) -> None:
        """The token works again, so stop asking for a new one."""
        for flow in self.entry.async_get_active_flows(self.hass, {SOURCE_REAUTH}):
            self.hass.config_entries.flow.async_abort(flow["flow_id"])

    async def run(self) -> None:
        """Loop until the entry is unloaded."""
        refused = False
        while True:
            certain = False  # an answer that a retry alone will not change
            try:
                await self.send_once()
            except EarAuthError as err:
                # Ask for a new token, but keep trying: the refusal may pass, and
                # BlueWatch never shows the old token again.
                certain = True
                self.failures += 1
                self.last_error = str(err)
                if not refused:
                    refused = True
                    _LOGGER.error("BlueWatch refused the ear token: %s", err)
                    self.entry.async_start_reauth(self.hass)
            except EarError as err:
                certain = isinstance(err, EarPausedError)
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
                if refused:
                    refused = False
                    self._close_reauth()
                self.failures = 0
                self.last_error = None
            self._show(not certain and self.failures < FAILURES_BEFORE_DISCONNECTED)
            await asyncio.sleep(
                min(MAX_RETRY_DELAY, SEND_INTERVAL * 2 ** min(self.failures, 4))
            )
