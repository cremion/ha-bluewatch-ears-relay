"""Constants for BlueWatch Ears Relay."""

DOMAIN = "bluewatch_ears_relay"

# Limits below follow the ear API of BlueWatch 2.1.1 (bluewatch/ears.py).
PROTOCOL_VERSION = 1
MAX_ITEMS_PER_POST = 200        # BlueWatch accepts 400
MAX_BYTES_PER_POST = 400_000    # BlueWatch accepts 512 KiB, envelope included
MAX_AGE_SECONDS = 45            # BlueWatch ignores anything older than 60
MAX_LISTENER_LEN = 48
MAX_NAME_LEN = 64
MAX_MAP_ENTRIES = 8
MAX_UUIDS = 24

SEND_INTERVAL = 5
MAX_RETRY_DELAY = 60
SOFTWARE = "ha-bluewatch-ears-relay 1.0.1"
