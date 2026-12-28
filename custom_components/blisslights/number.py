"""Numbers."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BleCoordinator, BlissConfigEntry, WifiCoordinator
from .entity import BleEntity, WifiEntity
from .scenes import to_byte, to_percent
from .wifi import DP_ROTATION_SPEED, DP_TIMER

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class BleNumberDescription(NumberEntityDescription):
    """One manual-control channel, shown as 0-100 %."""

    channel: str


BLE_NUMBERS = (
    BleNumberDescription(key="red", translation_key="red", channel="red",
                         icon="mdi:palette"),
    BleNumberDescription(key="green", translation_key="green", channel="green",
                         icon="mdi:palette"),
    BleNumberDescription(key="blue", translation_key="blue", channel="blue",
                         icon="mdi:palette"),
    BleNumberDescription(key="laser_brightness", translation_key="laser_brightness",
                         channel="laser", icon="mdi:creation"),
    BleNumberDescription(key="rotation_speed", translation_key="rotation_speed",
                         channel="motor", icon="mdi:speedometer"),
    BleNumberDescription(key="fading_speed", translation_key="fading_speed",
                         channel="fade", icon="mdi:brightness-6"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BlissConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    coordinator = entry.runtime_data
    if isinstance(coordinator, BleCoordinator):
        async_add_entities(BleChannel(coordinator, item) for item in BLE_NUMBERS)
        return
    entities: list[NumberEntity] = []
    if DP_ROTATION_SPEED in coordinator.data:
        entities.append(WifiRotationSpeed(coordinator))
    if DP_TIMER in coordinator.data:
        entities.append(WifiOffTimer(coordinator))
    async_add_entities(entities)


class BleChannel(BleEntity, NumberEntity):
    """Level of one colour, the laser, or the fading speed."""

    entity_description: BleNumberDescription
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(
        self, coordinator: BleCoordinator, description: BleNumberDescription
    ) -> None:
        """Initialise the number."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | None:
        """Return the level, or nothing while the projector is off."""
        channels = self.state_data.channels
        if not channels.lit:
            return None
        return to_percent(getattr(channels, self.entity_description.channel))

    async def async_set_native_value(self, value: float) -> None:
        """Set the level; 0 turns that part off."""
        await self.coordinator.async_apply(
            self.projector.adjust(**{self.entity_description.channel: to_byte(value)})
        )


class WifiRotationSpeed(WifiEntity, NumberEntity):
    """Rotation speed."""

    _attr_translation_key = "rotation_speed"
    _attr_icon = "mdi:speedometer"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator: WifiCoordinator) -> None:
        """Initialise the number."""
        super().__init__(coordinator, "rotation_speed")

    @property
    def native_value(self) -> int | None:
        """Return the speed."""
        return self.dp(DP_ROTATION_SPEED)

    async def async_set_native_value(self, value: float) -> None:
        """Set the speed."""
        await self.coordinator.async_write({DP_ROTATION_SPEED: int(value)})


class WifiOffTimer(WifiEntity, NumberEntity):
    """Countdown timer."""

    _attr_translation_key = "timer"
    _attr_icon = "mdi:timer-outline"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = 1440
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, coordinator: WifiCoordinator) -> None:
        """Initialise the number."""
        super().__init__(coordinator, "timer")

    @property
    def native_value(self) -> int | None:
        """Return the minutes left, rounded up."""
        seconds = self.dp(DP_TIMER)
        return -(-seconds // 60) if isinstance(seconds, int) else None

    async def async_set_native_value(self, value: float) -> None:
        """Set the timer; 0 cancels it."""
        await self.coordinator.async_write({DP_TIMER: int(value) * 60})
