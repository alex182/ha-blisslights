"""Constants for the BlissLights integration."""

from __future__ import annotations

DOMAIN = "blisslights"

CONF_CONNECTION = "connection"
CONNECTION_BLUETOOTH = "bluetooth"
CONNECTION_WIFI = "wifi"

# Bluetooth entry keys
CONF_MESH_NAME = "mesh_name"
CONF_MESH_PASSWORD = "mesh_password"
DEFAULT_MESH_PASSWORD = "123"

# Wi-Fi entry keys
CONF_DEVICE_ID = "device_id"
CONF_LOCAL_KEY = "local_key"
CONF_PROTOCOL = "protocol"
CONF_PRODUCT_ID = "product_id"
CONF_USER_CODE = "user_code"

BLE_POLL_SECONDS = 120
WIFI_POLL_SECONDS = 15
# Commands update the state immediately; one read this long after the last
# command of a burst confirms it.
REFRESH_DELAY_SECONDS = 3
