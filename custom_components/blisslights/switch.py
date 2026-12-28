"""Switches."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .ble import BleState, Channels, SkyLite
from .coordinator import BleCoordinator, BlissConfigEntry, WifiCoordinator
from .entity import BleEntity, WifiEntity
from .wifi import DP_ROTATION

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class BleSwitchDescription(SwitchEntityDescription):
    """Describes a Bluetooth switch."""

    value_fn: Callable[[Channels], int]
    set_fn: Callable[[SkyLite, bool], Awaitable[BleState]]


BLE_SWITCHES = (
    BleSwitchDescription(
        key="laser",
        translation_key="laser",
        icon="mdi:creation",
        value_fn=lambda channels: channels.laser,
        set_fn=lambda projector, on: projector.set_laser(on),
    ),
    BleSwitchDescription(
        key="rotation",
        translation_key="rotation",
        icon="mdi:rotate-3d-variant",
        value_fn=lambda channels: channels.motor,
        set_fn=lambda projector, on: projector.set_rotation(on),
    ),
    BleSwitchDescription(
        key="fading",
        translation_key="fading",
        icon="mdi:brightness-6",
        value_fn=lambda channels: channels.fade,
        set_fn=lambda projector, on: projector.set_fading(on),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BlissConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    coordinator = entry.runtime_data
    if isinstance(coordinator, BleCoordinator):
        async_add_entities(BleSwitch(coordinator, item) for item in BLE_SWITCHES)
    elif DP_ROTATION in coordinator.data:
        async_add_entities([WifiRotationSwitch(coordinator)])


class BleSwitch(BleEntity, SwitchEntity):
    """One on/off feature of a Bluetooth projector."""

    entity_description: BleSwitchDescription

    def __init__(
        self, coordinator: BleCoordinator, description: BleSwitchDescription
    ) -> None:
        """Initialise the switch."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        """Return whether the feature is on."""
        channels = self.state_data.channels
        return channels.lit and bool(self.entity_description.value_fn(channels))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self.coordinator.async_apply(
            self.entity_description.set_fn(self.projector, True)
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self.coordinator.async_apply(
            self.entity_description.set_fn(self.projector, False)
        )


class WifiRotationSwitch(WifiEntity, SwitchEntity):
    """Laser rotation of a Wi-Fi projector."""

    _attr_translation_key = "rotation"
    _attr_icon = "mdi:rotate-3d-variant"

    def __init__(self, coordinator: WifiCoordinator) -> None:
        """Initialise the switch."""
        super().__init__(coordinator, "rotation")

    @property
    def is_on(self) -> bool:
        """Return whether the motor runs."""
        return bool(self.dp(DP_ROTATION))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start the motor."""
        await self.coordinator.async_write({DP_ROTATION: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the motor."""
        await self.coordinator.async_write({DP_ROTATION: False})
