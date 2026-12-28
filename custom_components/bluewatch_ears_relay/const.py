"""Constants for BlueWatch Ears Relay."""

DOMAIN = "bluewatch_ears_relay"

# Options: what is not sent. Nothing is left out unless the user chooses to.
CONF_SKIP_PROXIES = "skip_proxies"
CONF_SKIP_DEVICES = "skip_devices"
CONF_MIN_RSSI = "min_rssi"

# Option: call each proxy by its area in Home Assistant.
CONF_ROOM_NAMES = "room_names"

# Option: send the names devices have in Home Assistant, if BlueWatch can take them.
CONF_DEVICE_NAMES = "device_names"
FEATURE_NAMES = "label"         # what such a BlueWatch lists under "features" in hello
ASK_AGAIN_SECONDS = 300         # it may have been updated since
ASK_TIMEOUT = 5                 # someone is waiting for the options screen

# Set by the switch, not on the options screen.
CONF_PAUSED = "paused"

# Limits below follow the ear API of BlueWatch 2.1.1 (bluewatch/ears.py).
PROTOCOL_VERSION = 1
MAX_ITEMS_PER_POST = 200        # BlueWatch accepts 400
MAX_BYTES_PER_POST = 400_000    # BlueWatch accepts 512 KiB, envelope included
MAX_AGE_SECONDS = 45            # BlueWatch ignores anything older than 60
MAX_LISTENER_LEN = 48
MAX_NAME_LEN = 64
MAX_MAP_ENTRIES = 8
MAX_UUIDS = 24

EARS_PAGE = "/ears"             # BlueWatch's report of what each ear hears

SEND_INTERVAL = 5
MAX_RETRY_DELAY = 60
FAILURES_BEFORE_DISCONNECTED = 2    # one failed delivery is not worth an alert
SILENT_AFTER_SECONDS = 120          # BlueWatch fades a listener after the same time
SHOW_ROUTINE_EVERY_SECONDS = 300    # keeps Home Assistant's history small
SOFTWARE = "ha-bluewatch-ears-relay 1.5.0"
