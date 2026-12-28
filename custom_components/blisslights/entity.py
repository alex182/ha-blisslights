"""Base entities."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .ble import BleState, SkyLite
from .const import CONF_DEVICE_ID, CONF_PRODUCT_ID, DOMAIN
from .coordinator import BleCoordinator, WifiCoordinator
from .wifi import KNOWN_PRODUCTS


class BleEntity(CoordinatorEntity[BleCoordinator]):
    """Entity of a Bluetooth projector."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: BleCoordinator, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        address = entry.data[CONF_ADDRESS]
        self._attr_unique_id = f"{address}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            name=entry.title,
            manufacturer="BlissLights",
            model="Sky Lite (Bluetooth)",
            sw_version=self.projector.firmware,
        )

    @property
    def projector(self) -> SkyLite:
        """Return the client."""
        return self.coordinator.projector

    @property
    def state_data(self) -> BleState:
        """Return the latest state."""
        return self.coordinator.data


class WifiEntity(CoordinatorEntity[WifiCoordinator]):
    """Entity of a Wi-Fi projector."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WifiCoordinator, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        device_id = entry.data[CONF_DEVICE_ID]
        product_id = entry.data.get(CONF_PRODUCT_ID)
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=entry.title,
            manufacturer="BlissLights",
            model=KNOWN_PRODUCTS.get(product_id or "", "Wi-Fi light"),
            model_id=product_id,
        )

    def dp(self, point: str) -> Any:
        """Return the value of a data point."""
        return self.coordinator.data.get(point)
