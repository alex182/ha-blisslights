"""Coordinators for both connection types."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
import logging
from typing import Any

from bleak import BleakClient
from bleak_retry_connector import establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .ble import (
    DEVICE_TYPE_STRIP,
    BleState,
    BlissBleError,
    Connect,
    SkyLite,
    TelinkSession,
)
from .const import (
    BLE_POLL_SECONDS,
    CONF_CONNECTION,
    CONF_DEVICE_ID,
    CONF_LOCAL_KEY,
    CONF_MESH_NAME,
    CONF_MESH_PASSWORD,
    CONF_PROTOCOL,
    CONNECTION_BLUETOOTH,
    DOMAIN,
    REFRESH_DELAY_SECONDS,
    WIFI_POLL_SECONDS,
)
from .trace import Trace, short_address
from .wifi import BlissWifiAuthError, BlissWifiError, TuyaProjector, discover

_LOGGER = logging.getLogger(__name__)

type BlissConfigEntry = ConfigEntry[BleCoordinator | WifiCoordinator]


def ble_connector(
    hass: HomeAssistant, address: str, trace: Trace | None = None
) -> Connect:
    """Return a function that connects through Home Assistant's Bluetooth."""

    async def connect(on_disconnect: Callable[[Any], None]) -> BleakClient:
        device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
        if device is None:
            if trace:
                trace.event(
                    "No connectable adapter or proxy can see the projector",
                    level=logging.WARNING,
                    count="not_in_range",
                )
            raise BlissBleError(
                "The projector is not in Bluetooth range, or a phone is connected to it"
            )
        if trace and (info := bluetooth.async_last_service_info(hass, address, True)):
            trace.event("Connecting via %s, RSSI %s dBm", info.source, info.rssi)
        return await establish_connection(
            BleakClient, device, address, disconnected_callback=on_disconnect
        )

    return connect


class BlissCoordinator[_DataT](DataUpdateCoordinator[_DataT]):
    """Shared behaviour."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, seconds: int) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=seconds),
            request_refresh_debouncer=Debouncer(
                hass, _LOGGER, cooldown=REFRESH_DELAY_SECONDS, immediate=False
            ),
        )

    async def async_apply(self, change: Awaitable[_DataT]) -> None:
        """Run a command, show its result now and confirm it shortly after."""
        try:
            data = await change
        except (BlissBleError, BlissWifiError) as err:
            raise HomeAssistantError(str(err)) from err
        self.async_set_updated_data(data)
        await self.async_request_refresh()

    async def async_close(self) -> None:
        """Release the connection."""
        raise NotImplementedError


class BleCoordinator(BlissCoordinator[BleState]):
    """Coordinator for a Bluetooth projector."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(hass, entry, BLE_POLL_SECONDS)
        address = entry.data[CONF_ADDRESS]
        trace = Trace(logging.getLogger(f"{__package__}.ble"), short_address(address))
        self.projector = SkyLite(
            TelinkSession(
                address,
                entry.data[CONF_MESH_NAME],
                entry.data[CONF_MESH_PASSWORD],
                ble_connector(hass, address, trace),
                trace,
            )
        )

    async def _async_setup(self) -> None:
        try:
            await self.projector.identify()
        except BlissBleError as err:
            raise UpdateFailed(str(err)) from err
        if self.projector.device_type == DEVICE_TYPE_STRIP:
            raise ConfigEntryError("BlissGlow LED strips are not supported")

    async def _async_update_data(self) -> BleState:
        try:
            return await self.projector.read()
        except BlissBleError as err:
            raise UpdateFailed(str(err)) from err

    async def async_close(self) -> None:
        """Release the connection."""
        await self.projector.close()


class WifiCoordinator(BlissCoordinator[dict[str, Any]]):
    """Coordinator for a Wi-Fi projector."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(hass, entry, WIFI_POLL_SECONDS)
        self.projector = TuyaProjector(
            entry.data[CONF_HOST],
            entry.data[CONF_DEVICE_ID],
            entry.data[CONF_LOCAL_KEY],
            entry.data[CONF_PROTOCOL],
        )

    async def _async_setup(self) -> None:
        """Follow the projector if its address changed since last time."""
        try:
            await self.hass.async_add_executor_job(self.projector.read)
        except BlissWifiAuthError as err:
            raise UpdateFailed(
                f"{err}. If you re-paired the light, its local key has changed: "
                "use Reconfigure"
            ) from err
        except BlissWifiError as err:
            found = await self.hass.async_add_executor_job(
                discover, self.config_entry.data[CONF_DEVICE_ID]
            )
            if found is None or found[0] == self.projector.host:
                raise UpdateFailed(str(err)) from err
            self.projector.trace.event(
                "Not reachable at %s; found again at %s",
                self.projector.host,
                found[0],
                level=logging.INFO,
            )
            self.projector.host = found[0]
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_HOST: found[0]},
            )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.hass.async_add_executor_job(self.projector.read)
        except BlissWifiError as err:
            raise UpdateFailed(str(err)) from err

    async def async_write(self, values: dict[str, Any]) -> None:
        """Set data points."""
        await self.async_apply(
            self.hass.async_add_executor_job(self.projector.write, values)
        )

    async def async_close(self) -> None:
        """Release the connection."""
        await self.hass.async_add_executor_job(self.projector.close)


def create_coordinator(
    hass: HomeAssistant, entry: ConfigEntry
) -> BleCoordinator | WifiCoordinator:
    """Create the coordinator that matches the entry."""
    if entry.data[CONF_CONNECTION] == CONNECTION_BLUETOOTH:
        return BleCoordinator(hass, entry)
    return WifiCoordinator(hass, entry)
