"""Config flow."""

from __future__ import annotations

from collections.abc import Mapping
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_HOST
from homeassistant.helpers import selector

from .ble import BlissBleAuthError, BlissBleError, SkyLite, TelinkSession
from .const import (
    CONF_CONNECTION,
    CONF_DEVICE_ID,
    CONF_LOCAL_KEY,
    CONF_MESH_NAME,
    CONF_MESH_PASSWORD,
    CONF_PRODUCT_ID,
    CONF_PROTOCOL,
    CONF_USER_CODE,
    CONNECTION_BLUETOOTH,
    CONNECTION_WIFI,
    DEFAULT_MESH_PASSWORD,
    DOMAIN,
)
from .coordinator import ble_connector
from .telink import VENDOR_ID
from .tuya_cloud import TuyaLoginError, fetch_devices, request_qr_code
from .wifi import KNOWN_PRODUCTS, BlissWifiAuthError, BlissWifiError, probe

_LOGGER = logging.getLogger(__name__)

# Many other lights use Telink's vendor id. These are the names a BlissLights
# projector has: the factory one, or the 12 hex digits its app assigns.
_LIKELY_NAME = re.compile(r"telink_mesh\d?|[0-9a-f]{12}")

BLE_TITLE = "Sky Lite"


class BlissLightsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a projector."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._address = ""
        self._mesh_name = ""
        self._user_code = ""
        self._qr_code = ""
        self._devices: dict[str, dict[str, Any]] = {}
        self._selected: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which kind of projector this is."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["pick_bluetooth", "tuya_app", "wifi_manual"],
        )

    # ------------------------------------------------------------ Bluetooth

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a projector found by Home Assistant."""
        if not _LIKELY_NAME.fullmatch(discovery_info.name):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._address = discovery_info.address
        self._mesh_name = discovery_info.name
        self.context["title_placeholders"] = {"name": f"{BLE_TITLE} {self._address}"}
        return await self.async_step_bluetooth_login()

    async def async_step_pick_bluetooth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick from the Telink devices in range."""
        configured = self._async_current_ids(include_ignore=False)
        found = {
            info.address: info.name
            for info in async_discovered_service_info(self.hass, connectable=True)
            if VENDOR_ID in info.manufacturer_data and info.address not in configured
        }
        if user_input is not None:
            self._address = user_input[CONF_ADDRESS]
            name = found.get(self._address, "")
            # Without a name, Home Assistant falls back to the address.
            self._mesh_name = "" if name == self._address else name
            await self.async_set_unique_id(self._address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return await self.async_step_bluetooth_login()
        if not found:
            return self.async_abort(reason="no_devices_found")
        likely_first = sorted(
            found.items(), key=lambda item: not _LIKELY_NAME.fullmatch(item[1])
        )
        return self.async_show_form(
            step_id="pick_bluetooth",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {address: f"{name} ({address})" for address, name in likely_first}
                    )
                }
            ),
        )

    async def async_step_bluetooth_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Check the mesh credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._async_check_ble(self._address, user_input)
            if not errors:
                return self.async_create_entry(
                    title=BLE_TITLE,
                    data={
                        CONF_CONNECTION: CONNECTION_BLUETOOTH,
                        CONF_ADDRESS: self._address,
                        **user_input,
                    },
                )
        return self.async_show_form(
            step_id="bluetooth_login",
            data_schema=self.add_suggested_values_to_schema(
                _BLE_SCHEMA,
                user_input
                or {
                    CONF_MESH_NAME: self._mesh_name,
                    CONF_MESH_PASSWORD: DEFAULT_MESH_PASSWORD,
                },
            ),
            errors=errors,
            description_placeholders={"address": self._address},
        )

    async def _async_check_ble(
        self, address: str, user_input: dict[str, Any]
    ) -> dict[str, str]:
        try:
            session = TelinkSession(
                address,
                user_input[CONF_MESH_NAME],
                user_input[CONF_MESH_PASSWORD],
                ble_connector(self.hass, address),
            )
        except ValueError:
            return {"base": "invalid_auth"}
        projector = SkyLite(session)
        try:
            await projector.read()
        except BlissBleAuthError:
            return {"base": "invalid_auth"}
        except BlissBleError as err:
            _LOGGER.warning("Could not connect to %s: %s", address, err)
            return {"base": "cannot_connect_ble"}
        finally:
            await projector.close()
        return {}

    # ------------------------------------------------------------ Wi-Fi

    async def async_step_tuya_app(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the user code of the Smart Life app."""
        errors: dict[str, str] = {}
        placeholders = {"error": ""}
        if user_input is not None:
            self._user_code = user_input[CONF_USER_CODE].strip()
            try:
                self._qr_code = await self.hass.async_add_executor_job(
                    request_qr_code, self._user_code
                )
            except TuyaLoginError as err:
                errors["base"] = "tuya_login"
                placeholders["error"] = str(err)
            except Exception:
                _LOGGER.exception("Could not reach Tuya")
                errors["base"] = "tuya_unreachable"
            else:
                return await self.async_step_tuya_scan()
        return self.async_show_form(
            step_id="tuya_app",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_USER_CODE): str}), user_input
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_tuya_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the QR code, then read the account's lights."""
        errors: dict[str, str] = {}
        placeholders = {"error": ""}
        if user_input is not None:
            try:
                devices = await self.hass.async_add_executor_job(
                    fetch_devices, self._user_code, self._qr_code
                )
            except TuyaLoginError as err:
                errors["base"] = "tuya_login"
                placeholders["error"] = str(err)
            except Exception:
                _LOGGER.exception("Could not read the devices from Tuya")
                errors["base"] = "tuya_unreachable"
            else:
                if not devices:
                    return self.async_abort(reason="no_devices_found")
                self._devices = {device["id"]: device for device in devices}
                return await self.async_step_tuya_device()
        return self.async_show_form(
            step_id="tuya_scan",
            data_schema=vol.Schema(
                {
                    vol.Optional("qr"): selector.QrCodeSelector(
                        selector.QrCodeSelectorConfig(
                            data=f"tuyaSmart--qrLogin?token={self._qr_code}",
                            scale=5,
                            error_correction_level=selector.QrErrorCorrectionLevel.QUARTILE,
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_tuya_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the light."""
        if user_input is not None:
            self._selected = self._devices[user_input[CONF_DEVICE_ID]]
            return await self.async_step_wifi_manual()
        known_first = sorted(
            self._devices.values(),
            key=lambda device: device["product_id"] not in KNOWN_PRODUCTS,
        )
        return self.async_show_form(
            step_id="tuya_device",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_ID): vol.In(
                        {
                            device["id"]: f"{device['name']} ({device['product_name']})"
                            for device in known_first
                        }
                    )
                }
            ),
        )

    async def async_step_wifi_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Check the local connection."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(
                user_input[CONF_DEVICE_ID], raise_on_progress=False
            )
            errors, data = await self._async_check_wifi(user_input)
            if not errors:
                self._abort_if_unique_id_configured(updates=data)
                return self.async_create_entry(
                    title=self._selected.get("name") or "BlissLights",
                    data={
                        CONF_CONNECTION: CONNECTION_WIFI,
                        CONF_PRODUCT_ID: self._selected.get("product_id", ""),
                        **data,
                    },
                )
        return self.async_show_form(
            step_id="wifi_manual",
            data_schema=self.add_suggested_values_to_schema(
                _WIFI_SCHEMA,
                user_input
                or {
                    CONF_DEVICE_ID: self._selected.get("id"),
                    CONF_LOCAL_KEY: self._selected.get("local_key"),
                },
            ),
            errors=errors,
        )

    async def _async_check_wifi(
        self, user_input: Mapping[str, Any]
    ) -> tuple[dict[str, str], dict[str, Any]]:
        device_id = user_input[CONF_DEVICE_ID].strip()
        local_key = user_input[CONF_LOCAL_KEY].strip()
        try:
            host, protocol, _ = await self.hass.async_add_executor_job(
                probe, user_input.get(CONF_HOST, "").strip(), device_id, local_key
            )
        except BlissWifiAuthError:
            return {"base": "invalid_key"}, {}
        except BlissWifiError as err:
            _LOGGER.warning("Could not connect to the projector: %s", err)
            return {"base": "cannot_connect_wifi"}, {}
        return {}, {
            CONF_HOST: host,
            CONF_DEVICE_ID: device_id,
            CONF_LOCAL_KEY: local_key,
            CONF_PROTOCOL: protocol,
        }

    # ------------------------------------------------------------ Reconfigure

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the credentials or address of an existing projector."""
        entry = self._get_reconfigure_entry()
        is_ble = entry.data[CONF_CONNECTION] == CONNECTION_BLUETOOTH
        errors: dict[str, str] = {}
        if user_input is not None:
            data = user_input
            if is_ble:
                # The running entry holds the only connection the projector
                # accepts, so release it before testing.
                if (coordinator := getattr(entry, "runtime_data", None)) is not None:
                    await coordinator.async_close()
                errors = await self._async_check_ble(entry.data[CONF_ADDRESS], user_input)
            else:
                errors, data = await self._async_check_wifi(
                    {CONF_DEVICE_ID: entry.data[CONF_DEVICE_ID], **user_input}
                )
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _BLE_SCHEMA if is_ble else _WIFI_RECONFIGURE_SCHEMA,
                user_input or entry.data,
            ),
            errors=errors,
        )


_BLE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_MESH_NAME): str,
        vol.Required(CONF_MESH_PASSWORD): str,
    }
)
_WIFI_RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_LOCAL_KEY): str,
        vol.Optional(CONF_HOST): str,
    }
)
_WIFI_SCHEMA = vol.Schema({vol.Required(CONF_DEVICE_ID): str}).extend(
    _WIFI_RECONFIGURE_SCHEMA.schema
)
