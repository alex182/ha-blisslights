"""Config flow."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_HOST, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util.color import color_RGB_to_hs, color_hs_to_RGB

from .ble import (
    MAX_LEVEL,
    SCENE_IDS,
    BlissBleAuthError,
    BlissBleError,
    Channels,
    SkyLite,
    TelinkSession,
)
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
from .scenes import CONF_SCENES, CustomScene, load, to_byte, to_percent
from .wifi import (
    DP_COLOUR,
    DP_COLOUR_MODE,
    DP_LASER,
    DP_LASER_BRIGHTNESS,
    DP_ROTATION,
    DP_ROTATION_SPEED,
    EFFECT_MUSIC,
    KNOWN_PRODUCTS,
    THEMES,
    BlissWifiAuthError,
    BlissWifiError,
    Colour,
    probe,
    to_tuya_brightness,
)

_LOGGER = logging.getLogger(__name__)

# Many other lights use Telink's vendor id. These are the names a BlissLights
# projector has: the factory one, or the 12 hex digits its app assigns.
_LIKELY_NAME = re.compile(r"telink_mesh\d?|[0-9a-f]{12}")

BLE_TITLE = "Sky Lite"


class BlissLightsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a projector."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> BlissOptionsFlow:
        """Return the scene editor."""
        return BlissOptionsFlow()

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


# ---------------------------------------------------------------- Scenes

_PERCENT = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=0, max=100, step=1, unit_of_measurement="%",
        mode=selector.NumberSelectorMode.SLIDER,
    )
)
_PERCENT_FROM_1 = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=1, max=100, step=1, unit_of_measurement="%",
        mode=selector.NumberSelectorMode.SLIDER,
    )
)
_LEVEL = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=[str(level) for level in range(1, MAX_LEVEL + 1)],
        translation_key="level",
    )
)
_NAME = {vol.Required(CONF_NAME): selector.TextSelector()}

_BLE_SCENE_SCHEMA = vol.Schema(
    {
        **_NAME,
        vol.Required("red"): _PERCENT,
        vol.Required("green"): _PERCENT,
        vol.Required("blue"): _PERCENT,
        vol.Required("laser"): _PERCENT,
        vol.Required("rotation_speed"): _PERCENT,
        vol.Required("level"): _LEVEL,
        vol.Required("fading_speed"): _PERCENT,
    }
)
_BLE_DEFAULTS = Channels(0, 0, 255, 255, 255, MAX_LEVEL, 0)


def _ble_form_values(channels: Channels) -> dict[str, Any]:
    return {
        "red": to_percent(channels.red),
        "green": to_percent(channels.green),
        "blue": to_percent(channels.blue),
        "laser": to_percent(channels.laser),
        "rotation_speed": to_percent(channels.motor),
        "level": str(min(max(channels.level, 1), MAX_LEVEL)),
        "fading_speed": to_percent(channels.fade),
    }


def _ble_scene_values(user_input: Mapping[str, Any]) -> Channels:
    return Channels(
        red=to_byte(user_input["red"]),
        green=to_byte(user_input["green"]),
        blue=to_byte(user_input["blue"]),
        laser=to_byte(user_input["laser"]),
        motor=to_byte(user_input["rotation_speed"]),
        level=int(user_input["level"]),
        fade=to_byte(user_input["fading_speed"]),
    )


def _wifi_scene_schema(data: Mapping[str, Any]) -> vol.Schema:
    fields: dict[Any, Any] = dict(_NAME)
    if DP_COLOUR in data:
        fields[vol.Required("colour")] = selector.ColorRGBSelector()
        fields[vol.Required("brightness")] = _PERCENT_FROM_1
    if DP_LASER in data:
        fields[vol.Required("laser")] = selector.BooleanSelector()
    if DP_LASER_BRIGHTNESS in data:
        fields[vol.Required("laser_brightness")] = _PERCENT_FROM_1
    if DP_ROTATION in data:
        fields[vol.Required("rotation")] = selector.BooleanSelector()
    if DP_ROTATION_SPEED in data:
        fields[vol.Required("rotation_speed")] = _PERCENT
    return vol.Schema(fields)


def _wifi_form_values(data: Mapping[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if colour := Colour.decode(data.get(DP_COLOUR)):
        values["colour"] = list(color_hs_to_RGB(colour.hue, colour.saturation))
        values["brightness"] = max(1, to_percent(colour.brightness))
    if isinstance(laser := data.get(DP_LASER_BRIGHTNESS), int):
        values["laser_brightness"] = max(1, round(laser / 10))
    for key, point in (("laser", DP_LASER), ("rotation", DP_ROTATION)):
        if point in data:
            values[key] = bool(data[point])
    if isinstance(speed := data.get(DP_ROTATION_SPEED), int):
        values["rotation_speed"] = speed
    return values


def _wifi_scene_values(user_input: Mapping[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if "colour" in user_input:
        hue, saturation = color_RGB_to_hs(*user_input["colour"])
        brightness = max(1, to_byte(user_input["brightness"]))
        values[DP_COLOUR] = Colour(hue, saturation, brightness).encode()
        values[DP_COLOUR_MODE] = True
    if "laser" in user_input:
        values[DP_LASER] = user_input["laser"]
    if "laser_brightness" in user_input:
        values[DP_LASER_BRIGHTNESS] = to_tuya_brightness(
            to_byte(user_input["laser_brightness"])
        )
    if "rotation" in user_input:
        values[DP_ROTATION] = user_input["rotation"]
    if "rotation_speed" in user_input:
        values[DP_ROTATION_SPEED] = int(user_input["rotation_speed"])
    return values


class BlissOptionsFlow(OptionsFlow):
    """Save, build and delete your own scenes."""

    @property
    def _is_ble(self) -> bool:
        return self.config_entry.data[CONF_CONNECTION] == CONNECTION_BLUETOOTH

    @property
    def _scenes(self) -> list[CustomScene]:
        return load(self.config_entry.options)

    def _coordinator(self) -> Any:
        return getattr(self.config_entry, "runtime_data", None)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to do."""
        options = ["add_current", "add_manual"]
        if self._scenes:
            options.append("delete")
        return self.async_show_menu(step_id="init", menu_options=options)

    def _check_name(self, name: str) -> str | None:
        name = name.strip()
        if not name:
            return "name_missing"
        builtin = SCENE_IDS if self._is_ble else [*THEMES, EFFECT_MUSIC]
        taken = {*builtin, *(scene.name for scene in self._scenes)}
        if name.casefold() in {item.casefold() for item in taken}:
            return "name_taken"
        return None

    def _save(self, scenes: list[CustomScene]) -> ConfigFlowResult:
        return self.async_create_entry(
            data={
                **self.config_entry.options,
                CONF_SCENES: [scene.as_dict() for scene in scenes],
            }
        )

    async def async_step_add_current(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save what the light shows now."""
        if (coordinator := self._coordinator()) is None:
            return self.async_abort(reason="not_loaded")
        if (values := coordinator.capture_scene()) is None:
            return self.async_abort(reason="light_off")
        errors: dict[str, str] = {}
        if user_input is not None:
            if error := self._check_name(user_input[CONF_NAME]):
                errors[CONF_NAME] = error
            else:
                scene = CustomScene(user_input[CONF_NAME].strip(), values)
                return self._save([*self._scenes, scene])
        return self.async_show_form(
            step_id="add_current", data_schema=vol.Schema(_NAME), errors=errors
        )

    async def async_step_add_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Build a scene with sliders."""
        coordinator = self._coordinator()
        if coordinator is None:
            return self.async_abort(reason="not_loaded")
        if self._is_ble:
            schema = _BLE_SCENE_SCHEMA
            state = coordinator.data
            lit = state is not None and state.channels.lit
            suggested = _ble_form_values(state.channels if lit else _BLE_DEFAULTS)
        else:
            schema = _wifi_scene_schema(coordinator.data)
            suggested = _wifi_form_values(coordinator.data)
        errors: dict[str, str] = {}
        if user_input is not None:
            if error := self._check_name(user_input[CONF_NAME]):
                errors[CONF_NAME] = error
            elif self._is_ble:
                channels = _ble_scene_values(user_input)
                if not channels.lit:
                    errors["base"] = "nothing_lit"
                else:
                    values: dict[str, Any] = asdict(channels)
            else:
                values = _wifi_scene_values(user_input)
            if not errors:
                scene = CustomScene(user_input[CONF_NAME].strip(), values)
                return self._save([*self._scenes, scene])
        return self.async_show_form(
            step_id="add_manual",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or suggested
            ),
            errors=errors,
        )

    async def async_step_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Delete scenes."""
        names = [scene.name for scene in self._scenes]
        if user_input is not None:
            remove = set(user_input["scenes"])
            return self._save([s for s in self._scenes if s.name not in remove])
        return self.async_show_form(
            step_id="delete",
            data_schema=vol.Schema(
                {
                    vol.Required("scenes"): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=names, multiple=True)
                    )
                }
            ),
        )
