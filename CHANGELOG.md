# Changelog

Each version's section becomes its release notes. A pull request that raises `version` in
`manifest.json` adds its section here.

## 1.5.0: device names

**New option: send device names.** BlueWatch then shows what a device is called in Home Assistant, such as Garage temperature sensor. Click the gear of the entry to turn it on. It is off by default.

- It needs a BlueWatch that supports it. With any other, the switch is greyed out, and everything works as before.
- It works for devices that Home Assistant has set up over Bluetooth, with an address that never changes.
- Turn it off and BlueWatch forgets each name the next time it hears that device.

Nothing to set up again. Restart Home Assistant after updating.

## 1.4.1: one name for each proxy

- **Fixed:** a proxy could appear under two names in Home Assistant, such as "BLE Proxy Front" and "ble-proxy-front", depending on whether it was online. It now always has the name that BlueWatch shows. Labels on the device page may change. Entity IDs, automations and what is sent to BlueWatch stay the same.

Restart Home Assistant after updating.

## 1.4.0: alerts, counts and a pause switch

- **Devices heard by each proxy:** a new entity for every proxy. Useful for placing proxies, and for spotting one that hears much less than it used to.
- **A ready-made alert:** a blueprint tells you when BlueWatch stops receiving, or when a proxy goes silent or offline, and again when it is back. Import it from the README.
- **A switch to pause sending:** turn off Sending on the device, for example from an automation while guests are staying. What is heard while it is off is never sent, also not later, and a restart doesn't turn it back on.
- **Fixed:** a proxy that is completely offline now counts as silent. Before, it disappeared from the list.

Nothing to set up again. Restart Home Assistant after updating.

## 1.3.0: name proxies by room

**New option: name proxies by room.** BlueWatch then shows the area each proxy has in Home Assistant, such as Kitchen, in place of the proxy's name. Click the gear of the entry to turn it on. It is off by default.

- Give each proxy its area first, on its own device page. Proxies without an area keep their name.
- BlueWatch treats the new names as new listeners: history stays under the old names, and calibration has to be entered again.

Nothing else changes. Restart Home Assistant after updating.

## 1.2.1: choose what is sent

Covers everything since 1.1.0. The release named 1.1.1 was tagged late and already contained most of this.

- **Choose what is sent:** leave out proxies, devices by Bluetooth address, or weak signals. Click the gear of the entry. Everything is sent until you change this.
- **More kinds of BlueWatch address:** self-signed HTTPS certificates, and addresses with a path.
- The same ear can't be added twice.
- The device's Visit link opens BlueWatch's Ears page.
- The diagnostics show silent proxies, observations BlueWatch skipped, and versions.

Your saved address and token stay as they are. Restart Home Assistant after updating.

## 1.1.1: Ears page link

The device's Visit link now opens BlueWatch's Ears page, not its home page. Nothing else changes.

Restart Home Assistant after updating.

## 1.1.0: device page

**The BlueWatch connection is now a device in Home Assistant**, with a link that opens BlueWatch and three entities:

- Connection: whether BlueWatch is accepting deliveries, and why not if it isn't
- Last delivery
- Proxies reporting: how many heard something in the last 2 minutes, and which are silent

**Changing the BlueWatch address no longer needs the token.** In Reconfigure, leave the token empty to keep the saved one.

Nothing to set up again. Restart Home Assistant after updating.

## 1.0.1: fixes

Fixes from a review of 1.0.0.

- If BlueWatch refuses the token, the relay keeps trying and recovers by itself. Before, it stopped until you entered a new token or restarted Home Assistant.
- A line break or other stray character in a pasted token gives a normal error message.
- Reconfigure can no longer point two entries at the same ear.
- Proxies with long, similar names stay separate listeners.
- For devices with many data entries, the newest are sent, not the oldest.
- Very large batches are split to fit BlueWatch's size limit.

Your saved address and token stay as they are. Restart Home Assistant after updating.

## 1.0.0: first release

Sends what Home Assistant's Bluetooth proxies and adapters hear to BlueWatch, with each one as its own listener.

Needs Home Assistant 2026.10.4 or newer and BlueWatch 2.1.0 or newer. Install and setup steps are in the README.
