#!/usr/bin/env python3
"""
Offline checks for the BlueWatch Ears Relay integration.

    python3 -I tests/test_bluewatch_ears_relay.py

Must print "failures: 0". Standard library only: Home Assistant is replaced by small stand-ins, so
this proves the relay's own logic and the wiring, not HA's behaviour. Touches nothing live.

What it checks
  * Every .py file parses; manifest.json / const.py agree on the domain; the domain is the folder.
  * Listener names: the " (MAC)" suffix goes, duplicates stay distinct, BlueWatch's length limit.
  * Observations: BlueWatch ear format, hex payloads, stale and signal-less ones left out.
  * Delivery: each observation once; kept and retried after a failure; big batches are split.
  * Setup screen texts exist for every step, error and field in config_flow.py.
"""
import ast
import asyncio
import importlib.util
import json
import re
import sys
import time
import types
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "bluewatch_ears_relay"
COMP = ROOT / "custom_components" / DOMAIN
failures = 0


def check(name, ok, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("ok    " if ok else "FAIL  ") + name + (f"  {detail}" if detail and not ok else ""))


def module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


class Any_:
    def __init__(self, *a, **k):
        pass


SCANNERS = []
module("homeassistant").__path__ = []
bt = module("homeassistant.components.bluetooth", async_current_scanners=lambda hass: list(SCANNERS))
module("homeassistant.components", bluetooth=bt).__path__ = []
module("homeassistant.config_entries", ConfigEntry=Any_, SOURCE_REAUTH="reauth")
module("homeassistant.core", HomeAssistant=Any_, callback=lambda f: f)
ClientError = type("ClientError", (Exception,), {})
module("homeassistant.helpers").__path__ = []
module("homeassistant.helpers.storage", Store=Any_)
module("aiohttp", ClientError=ClientError,
       ClientConnectorCertificateError=type("ClientConnectorCertificateError", (ClientError,), {}),
       ClientSession=Any_, ClientTimeout=Any_)
module("yarl", URL=Any_)
module("relaypkg").__path__ = [str(COMP)]
AREAS = {}
KNOWN = {}
NAMES = {}
module("relaypkg.rooms", proxy_areas=lambda hass: dict(AREAS), proxy_names=lambda hass: dict(KNOWN),
       device_names=lambda hass: dict(NAMES))


def load(name):
    spec = importlib.util.spec_from_file_location(f"relaypkg.{name}", COMP / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---- files ----
for path in sorted(COMP.glob("*.py")):
    try:
        ast.parse(path.read_text(encoding="utf-8"))
        check(f"parses: {path.name}", True)
    except SyntaxError as err:
        check(f"parses: {path.name}", False, str(err))
const, api, relay = load("const"), load("api"), load("relay")
manifest = json.loads((COMP / "manifest.json").read_text(encoding="utf-8"))
check("manifest and const name the folder's domain", manifest["domain"] == const.DOMAIN == DOMAIN)
check("manifest version matches the software string", const.SOFTWARE.endswith(manifest["version"]))
spec = importlib.util.spec_from_file_location("release_notes", ROOT / ".github/release_notes.py")
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)
try:
    title, notes = release_notes.entry(manifest["version"])
    check("the changelog has notes for this version", bool(title and notes))
except SystemExit as err:
    check("the changelog has notes for this version", False, str(err))
check("manifest has a category (HACS warns without one)", bool(manifest.get("categories")))
check("manifest depends on bluetooth", "bluetooth" in manifest["dependencies"])


# ---- names ----
class Scanner:
    def __init__(self, source, name):
        self.source, self.name = source, name
        self.discovered_device_timestamps = {}
        self.discovered_devices_and_advertisement_data = {}

    def hear(self, mac, rssi=-60, ago=0.0, **adv):
        fields = dict(rssi=rssi, local_name=None, tx_power=None, manufacturer_data={},
                      service_uuids=[], service_data={})
        fields.update(adv)
        self.discovered_device_timestamps[mac] = time.monotonic() - ago
        self.discovered_devices_and_advertisement_data[mac] = (
            types.SimpleNamespace(name=None), types.SimpleNamespace(**fields))


bedroom = Scanner("AA:00:00:00:00:01", "proxy-bedroom (AA:00:00:00:00:01)")
kitchen = Scanner("AA:00:00:00:00:02", "proxy-kitchen (AA:00:00:00:00:02)")
check("listener names lose the MAC suffix", relay.listener_names([bedroom, kitchen]) == {
    bedroom.source: "proxy-bedroom", kitchen.source: "proxy-kitchen"})
twins = relay.listener_names([Scanner("AA:00:00:00:00:03", "x" * 60), Scanner("AA:00:00:00:00:04", "x" * 60)])
check("same names stay distinct and short", len(set(twins.values())) == 2
      and all(len(n) <= const.MAX_LISTENER_LEN for n in twins.values()), str(twins))

long = "Upstairs hallway bluetooth proxy behind the bookcase "
near = relay.listener_names([Scanner("AA:00:00:00:00:05", long + "north"), Scanner("AA:00:00:00:00:06", long + "south")])
check("long names that differ only at the end stay distinct", len(set(near.values())) == 2
      and all(len(n) <= const.MAX_LISTENER_LEN for n in near.values()), str(near))


# ---- observations and delivery ----
class Client:
    def __init__(self):
        self.posts, self.fail = [], False

    async def heard(self, items):
        if self.fail:
            raise api.EarError("down")
        self.posts.append(items)
        return len(items), 0


SCANNERS[:] = [bedroom, kitchen]
TAG = "C0:DE:00:00:00:01"
bedroom.hear(TAG, -80, local_name="Tag", tx_power=-59, manufacturer_data={76: b"\x02\x15"},
         service_uuids=["0000180f-0000-1000-8000-00805f9b34fb"], service_data={"fe2c": b"\x0a"})
kitchen.hear(TAG, -50, ago=10)
kitchen.hear("C0:DE:00:00:00:02", ago=const.MAX_AGE_SECONDS + 1)
kitchen.hear("C0:DE:00:00:00:03", rssi=-127)
client = Client()
r = relay.Relay(None, None, client)
asyncio.run(r.send_once())
sent = {(i["by"], i["mac"]): i for i in client.posts[0]}
check("one observation per proxy; stale and signal-less left out",
      set(sent) == {("proxy-bedroom", TAG), ("proxy-kitchen", TAG)}, str(set(sent)))
item = dict(sent[("proxy-bedroom", TAG)])
item.pop("at")
check("ear format", item == {"mac": TAG, "rssi": -80, "by": "proxy-bedroom", "name": "Tag", "tx": -59,
      "m": {"76": "0215"}, "u": ["0000180f-0000-1000-8000-00805f9b34fb"], "s": {"fe2c": "0a"}}, str(item))
check("age is kept", 9 < time.time() - sent[("proxy-kitchen", TAG)]["at"] < 12)
asyncio.run(r.send_once())
check("nothing new: an empty keep-alive, no repeats", client.posts[-1] == [])
client.fail = True
bedroom.hear(TAG, -70)
try:
    asyncio.run(r.send_once())
    check("a failed delivery raises", False)
except api.EarError:
    check("a failed delivery raises", True)
client.fail = False
asyncio.run(r.send_once())
check("and is retried", [i["rssi"] for i in client.posts[-1]] == [-70])
for n in range(const.MAX_ITEMS_PER_POST * 2 + 5):
    bedroom.hear(f"D0:00:00:00:{n >> 8:02X}:{n & 255:02X}")
client.posts.clear()
asyncio.run(r.send_once())
check("big batches are split", [len(p) for p in client.posts] == [const.MAX_ITEMS_PER_POST] * 2 + [5])
big = {"x": "0" * 3000}
parts = relay.split_batch([(None, 0, big)] * const.MAX_ITEMS_PER_POST)
check("batches stay under BlueWatch's size limit", sum(map(len, parts)) == const.MAX_ITEMS_PER_POST
      and all(len(json.dumps([i[2] for i in p])) < 512 * 1024 for p in parts), str([len(p) for p in parts]))
many = types.SimpleNamespace(rssi=-50, local_name=None, tx_power=None, service_uuids=[], service_data={},
                             manufacturer_data={n: b"x" for n in range(12)})
kept = list(relay.build_item(TAG, None, many, "x", 0)["m"])
check("the newest manufacturer data is kept", kept == [str(n) for n in range(4, 12)], str(kept))

# ---- what the entities show ----
quiet = Scanner("AA:00:00:00:00:07", "proxy-quiet")
quiet.hear(TAG, ago=const.SILENT_AFTER_SECONDS + 5)
SCANNERS[:] = [kitchen, quiet, Scanner("AA:00:00:00:00:08", "proxy-empty")]
kitchen.hear(TAG)
r = relay.Relay(None, None, Client())
shown = []
stop = r.subscribe(lambda: shown.append(r.status))
asyncio.run(r.send_once())
r._show(True)
check("silent proxies are told apart", r.status.reporting == ("proxy-kitchen",)
      and r.status.silent == ("proxy-empty", "proxy-quiet"), str(r.status))
first = r.status.last_delivery
asyncio.run(r.send_once())
r._show(True)
check("a routine delivery is not a new state", len(shown) == 1 and r.status.last_delivery == first)
r.last_error = "down"
r._show(False)
check("a lost connection shows the exact last delivery and why", len(shown) == 2
      and r.status.last_delivery == r.last_delivery > first and r.status.problem == "down")
stop()
r._show(True)
check("no updates after unsubscribing", len(shown) == 2 and r.status.problem is None)

# ---- what is left out ----
def heard_with(**options):
    """(proxy, device) pairs that are sent with these options."""
    client = Client()
    r = relay.Relay(None, types.SimpleNamespace(options=options), client)
    asyncio.run(r.send_once())
    return {(i["by"], i["mac"]) for i in client.posts[0]}, r


near = Scanner("AA:00:00:00:00:09", "proxy")
far = Scanner("AA:00:00:00:00:0A", "proxy")
OTHER = "C0:DE:00:00:00:09"
near.hear(TAG, -50)
near.hear(OTHER, -90)
far.hear(TAG, -80)
SCANNERS[:] = [near, far]
N, F = "proxy 00:09", "proxy 00:0A"
check("no options: everything is sent", heard_with()[0] == {(N, TAG), (N, OTHER), (F, TAG)})
sent, r = heard_with(skip_proxies=[far.source])
check("a proxy can be left out, and the others keep their names",
      sent == {(N, TAG), (N, OTHER)} and r.listeners == [N], str(sent))
check("a device can be left out", heard_with(skip_devices=[TAG])[0] == {(N, OTHER)})
check("weak signals can be left out", heard_with(min_rssi=-80)[0] == {(N, TAG), (F, TAG)})

# ---- names by room ----
AREAS.update({near.source: "Kitchen", far.source: "Attic"})
sent, r = heard_with(room_names=True)
check("proxies are named by room", r.listeners == ["Attic", "Kitchen"] and ("Attic", TAG) in sent, str(sent))
check("only when asked", heard_with()[1].listeners == [N, F])
AREAS.pop(far.source)
check("no area: the name stays", heard_with(room_names=True)[1].listeners == ["Kitchen", F])
door = Scanner("AA:00:00:00:00:0B", "proxy-door")
window = Scanner("AA:00:00:00:00:0C", "proxy-window")
AREAS.update({door.source: "Hall", window.source: "Hall"})
SCANNERS[:] = [door, window]
both = heard_with(room_names=True)[1].listeners
SCANNERS[:] = [door]
alone = heard_with(room_names=True)[1].listeners
check("a shared room adds the proxy's name", both == ["Hall (proxy-door)", "Hall (proxy-window)"], str(both))
check("and stays that way while the other proxy is offline", alone == ["Hall (proxy-door)"], str(alone))
clash = relay.use_rooms({"AA:00:00:00:00:01": "Kitchen", "AA:00:00:00:00:02": "x"}, {"AA:00:00:00:00:02": "Kitchen"})
check("a room and a proxy with one name stay distinct", len(set(clash.values())) == 2, str(clash))
long_room = relay.use_rooms({"AA:00:00:00:00:01": "p"}, {"AA:00:00:00:00:01": "r" * 80})
check("long rooms fit", len(long_room["AA:00:00:00:00:01"]) == const.MAX_LISTENER_LEN)
SCANNERS[:] = [near, far]

# ---- counts, offline proxies and pausing ----
AREAS.clear()
hall = Scanner("AA:00:00:00:00:0D", "proxy-hall")
gone = "AA:00:00:00:00:0E"
KNOWN.update({hall.source: "proxy-hall (AA:00:00:00:00:0D)", gone: f"proxy-gone ({gone})"})
SCANNERS[:] = [hall]
hall.hear(TAG)
hall.hear(OTHER, ago=const.SILENT_AFTER_SECONDS + 5)
client = Client()
r = relay.Relay(None, types.SimpleNamespace(options={}), client)
asyncio.run(r.send_once())
r._show(True)
check("devices heard recently are counted", r.status.heard == {hall.source: 1, gone: 0}, str(r.status.heard))
check("an offline proxy counts as silent", r.status.silent == ("proxy-gone",), str(r.status))
hall.hear("C0:DE:00:00:00:0A")
asyncio.run(r.send_once())
r._show(True)
check("a slightly different count waits", r.heard[hall.source] == 2 and r.status.heard[hall.source] == 1)
SCANNERS[:] = []
asyncio.run(r.send_once())
r._show(True)
check("going silent shows at once", r.status.heard[hall.source] == 0)

SCANNERS[:] = [hall]
hall.hear(TAG, -41)
r.pause(True)
client.posts.clear()
hall.hear(TAG, -42)
asyncio.run(r.send_once())
check("paused: only an empty keep-alive", client.posts == [[]], str(client.posts))
check("paused: proxies are still counted", r.heard[hall.source] > 0)
hall.hear(TAG, -43)
r.pause(False)
client.posts.clear()
asyncio.run(r.send_once())
check("nothing heard while paused is sent later", client.posts == [[]], str(client.posts))
hall.hear(TAG, -44)
asyncio.run(r.send_once())
check("then sending goes on", [i["rssi"] for i in client.posts[-1]] == [-44])
client.posts.clear()
hall.hear(TAG, -45)
asyncio.run(relay.Relay(None, types.SimpleNamespace(options={"paused": True}), client).send_once())
check("a restart does not resume", client.posts == [[]])
KNOWN.clear()

# ---- names from Home Assistant ----
class Disk:
    saved = None

    async def async_save(self, data):
        self.saved = list(data)


def named_relay(client, features, named=(), **options):
    disk = Disk()
    info = {"bluewatch": "x", **({"features": features} if features is not None else {})}
    return relay.Relay(None, types.SimpleNamespace(options=options), client, info, disk, named), disk


def labels(r, client):
    """What the next delivery says about names: {address: label}."""
    hall.hear(TAG)
    hall.hear(OTHER)
    client.posts.clear()
    asyncio.run(r.send_once())
    return {i["mac"]: i["label"] for part in client.posts for i in part if "label" in i}


NAMES[TAG] = "Garage sensor " + "x" * 80
client = Client()
for features in (None, [], ["other"], "label", {"label": 1}):
    r, disk = named_relay(client, features, device_names=True)
    check(f"no names for a BlueWatch that says {features!r}", labels(r, client) == {} and disk.saved is None)
r, disk = named_relay(client, ["label"])
check("option off: no names", labels(r, client) == {} and disk.saved is None)
r, disk = named_relay(client, ["other", "label"], device_names=True)
got = labels(r, client)
check("a name is sent for the devices that have one", set(got) == {TAG}
      and got[TAG].startswith("Garage sensor") and len(got[TAG]) == const.MAX_NAME_LEN, str(got))
check("and noted", disk.saved == [TAG], str(disk.saved))
NAMES.clear()
client.fail = True
try:
    labels(r, client)
except api.EarError:
    pass
client.fail = False
check("a lost name is cleared, also after a failed delivery", disk.saved == [TAG] and labels(r, client) == {TAG: ""})
check("once", disk.saved == [] and labels(r, client) == {})
NAMES[TAG] = "Garage sensor"
r, disk = named_relay(client, ["label"], named=[TAG, "C0:DE:00:00:00:77"])
check("option turned off: names are cleared when a device is heard", labels(r, client) == {TAG: ""}
      and disk.saved == ["C0:DE:00:00:00:77"], str(disk.saved))
r, disk = named_relay(client, ["label"], device_names=True, skip_devices=[TAG])
check("a device that is left out has no name sent", labels(r, client) == {})
r, disk = named_relay(client, ["label"], device_names=True, paused=True)
check("nothing while paused", labels(r, client) == {} and client.posts == [[]])


async def hello():
    asked.append(1)
    return {"bluewatch": "y", "features": ["label"]}


asked = []
client.hello = hello
r, disk = named_relay(client, None, device_names=True)
first = labels(r, client)
r._asked -= const.ASK_AGAIN_SECONDS + 1
check("a BlueWatch that is updated later gets names", first == {} and labels(r, client) == {TAG: "Garage sensor"}
      and labels(r, client) and len(asked) == 1 and r.bluewatch_version == "y")
r, disk = named_relay(client, None)
r._asked -= const.ASK_AGAIN_SECONDS + 1
check("without the option it isn't asked again", labels(r, client) == {} and len(asked) == 1)
NAMES.clear()

# ---- setup screen texts ----
flow = (COMP / "config_flow.py").read_text(encoding="utf-8")
texts = json.loads((COMP / "translations/en.json").read_text(encoding="utf-8"))["config"]
errors = set(re.findall(r'(?:CONF_URL|CONF_TOKEN|"base"): "(\w+)"', flow))
check("every error has a text", bool(errors) and errors <= set(texts["error"]), str(errors - set(texts["error"])))
steps = {"user", "reconfigure", "reauth_confirm"}
check("every step has texts for every field", set(texts["step"]) == steps
      and all(set(s["data"]) == {"url", "token", "verify_ssl"} == set(s["data_description"]) for s in texts["step"].values()))
entities = json.loads((COMP / "translations/en.json").read_text(encoding="utf-8"))["entity"]
used = {p: set(re.findall(r'(?:entry|__init__\(entry), "(\w+)"', (COMP / f"{p}.py").read_text(encoding="utf-8")))
        for p in ("binary_sensor", "sensor", "switch")}
check("every entity has a name", used == {p: set(e) for p, e in entities.items()}, str(used))

print(f"failures: {failures}")
sys.exit(1 if failures else 0)
