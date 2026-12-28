# BlueWatch Ears Relay (unofficial)

A Home Assistant integration that sends what your Bluetooth proxies hear to
[BlueWatch](https://github.com/PolarPatch/BlueWatch). Each proxy or Bluetooth adapter shows up in
BlueWatch as its own listener, so you can see which room a device is nearest to.

This is not an official BlueWatch project.

## Why this exists

BlueWatch can use extra listeners around the house, called *ears*. For Home Assistant, its README
says to install the *BlueWatch Ears* integration, but doesn't link to it, and we couldn't find it
published anywhere (December 2026). This integration was written to fill that gap, using the ear
connection BlueWatch already has.

If the official integration is available to you, look at that one first. Don't run both against the
same BlueWatch, or everything your proxies hear is sent twice.

## What you need

- Home Assistant 2026.10.4 or newer, with at least one Bluetooth adapter or Bluetooth proxy
- BlueWatch 2.1.0 or newer, reachable from Home Assistant
- [HACS](https://hacs.xyz)

## Install

1. In Home Assistant, open **HACS**.
2. Open the three-dot menu at the top right and choose **Custom repositories**.
3. Paste `https://github.com/cremion/ha-bluewatch-ears-relay`, choose the type **Integration**, and add it.
4. Search HACS for **BlueWatch Ears Relay**, open it and download it.
5. Restart Home Assistant.

If you copied the relay into `custom_components` by hand before, HACS replaces those files. Your
setup and token are kept.

## Connect it to BlueWatch

1. In BlueWatch, go to **Config > Ears** and create an ear. Copy the token (it starts with `bwear_`);
   BlueWatch shows it only once.
2. In Home Assistant, go to **Settings > Devices & services > Add integration** and choose
   **BlueWatch Ears Relay (unofficial)**.
3. Enter the address you open BlueWatch with, including the port (for example `http://myserver:8080`),
   and the token.

Your proxies appear as listeners under that ear in BlueWatch.

To change the address later, open **Settings > Devices & services > BlueWatch Ears Relay
(unofficial)**, then the three-dot menu of the entry, then **Reconfigure**. Leave the token empty to keep
the saved one.

**HTTPS with a self-signed certificate:** turn off **Check the HTTPS certificate** in the setup screen.
Do this only on a network you trust.

**BlueWatch behind a reverse proxy:** an address with a path, such as `https://example.com/bluewatch`,
works if the proxy passes that path on to BlueWatch.

## Choose what is sent

By default everything your proxies hear is sent, including your neighbors' and visitors' devices. In
**Settings > Devices & services > BlueWatch Ears Relay (unofficial)**, click the gear of the entry to
leave out:

- **Proxies**, for example the one next to a neighbor's wall
- **Devices**, by Bluetooth address. This only works for devices whose address never changes. Phones
  change theirs regularly
- **Weak signals**, which mostly come from outside your home

What you leave out never goes to BlueWatch. What was sent before stays there until BlueWatch deletes it.

## Name proxies by room

In the same screen, **Name proxies by room** makes BlueWatch show the area each proxy has in Home
Assistant, such as *Kitchen*, in place of the proxy's name.

- Give each proxy its area first, on its own device page in Home Assistant. Proxies without an area
  keep their name
- If two proxies share an area, the proxy's name is added: *Kitchen (proxy-window)*
- BlueWatch treats the new names as new listeners. History stays under the old names, and calibration
  under **Config > Ears** has to be entered again. The same happens if you rename an area later

## Send device names

In the same screen, **Send device names** makes BlueWatch show what a device is called in Home
Assistant, such as *Garage temperature sensor*. It is off by default.

- This needs a BlueWatch that supports it. With any other, the switch is greyed out. BlueWatch is asked
  each time you open the screen, so after updating it, open the screen again
- It works for devices that Home Assistant has set up over Bluetooth, with an address that never
  changes. Phones and many wearables change theirs regularly
- Devices you leave out, proxies and adapters are never named, and nothing is sent while sending is paused
- Turn it off and BlueWatch forgets each name the next time it hears that device. Do this before
  you remove the integration, if you don't want the names to stay in BlueWatch

## The device in Home Assistant

The connection is a device with a link that opens BlueWatch's Ears page, and these entities:

| Entity | Shows |
|---|---|
| Connection | On while BlueWatch accepts deliveries. Goes off after two failed deliveries in a row, or at once if BlueWatch refuses the token or the ear is paused. The `problem` attribute says why |
| Last delivery | When BlueWatch last accepted a delivery. Refreshed every 5 minutes, and exact once the connection is lost |
| Proxies reporting | How many proxies and adapters heard something in the last 2 minutes. The attributes name the reporting and the silent ones |
| Devices heard by ... | One for each proxy: how many devices it heard in the last 2 minutes. 0 when it is silent or offline. Refreshed every 5 minutes, and at once when it goes to 0 or comes back. Counts everything the proxy hears, also what you chose not to send |
| Sending | Turn off to pause. BlueWatch then gets nothing that is heard, also not later. It stays off after a restart, until you turn it on. Connection stays on, because the relay keeps checking it |

## Alerts

A ready-made automation tells you when BlueWatch stops receiving, or when a proxy goes silent or
offline, and again when it is back:

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fcremion%2Fha-bluewatch-ears-relay%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbluewatch_ears_relay%2Falert.yaml)

Choose the relay's **Connection**, the **Devices heard by ...** entity of each proxy to watch, how long a
problem must last, and where to send the notification.

If you write your own, watch **Connection** for both `off` and `unavailable`: it is unavailable if Home
Assistant starts while BlueWatch can't be reached.

## How it works

- Every 5 seconds it reads the Bluetooth history Home Assistant already keeps for each proxy, and
  sends what is new. It doesn't connect to the proxies, start scans or transmit anything over Bluetooth.
- Data goes only to the BlueWatch address you enter. With an `http://` address, the token and the data
  travel unencrypted, so use that only on a network you trust.
- If BlueWatch can't be reached, it logs one warning and keeps trying. Anything older than 45 seconds is
  dropped, not sent late.
- If BlueWatch refuses the token, Home Assistant asks you for a new one.

## If something is wrong

Go to **Settings > Devices & services > BlueWatch Ears Relay (unofficial)** and download the
diagnostics. They show which listeners are silent, how much BlueWatch accepted and skipped, the
versions and the last error. BlueWatch skips observations that are invalid, more than a minute old or
dated in the future, so a growing number can mean that a clock is wrong. The diagnostics include
your BlueWatch address and proxy names, but never the token.

Report problems in [Issues](https://github.com/cremion/ha-bluewatch-ears-relay/issues).

## Tests

    python3 -I tests/test_bluewatch_ears_relay.py

It must print `failures: 0`. It needs only Python, not Home Assistant.

The tests in `tests/ha` run the relay inside a real Home Assistant (Python 3.14):

    pip install -r tests/ha/requirements.txt
    python3 -m pytest tests/ha

Every Monday, `tests/ha/newest.py` tries the relay in the newest Home Assistant.

## Releases

A pull request that raises `version` in `manifest.json` also adds that version's section to
[CHANGELOG.md](CHANGELOG.md). Once it is merged and the checks pass on `main`, the release publishes
itself. A pull request that leaves the version alone releases nothing.

## License

[MIT](LICENSE)
