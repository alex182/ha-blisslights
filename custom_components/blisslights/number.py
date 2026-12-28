"""Numbers (Wi-Fi projectors only)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BlissConfigEntry, WifiCoordinator
from .entity import WifiEntity
from .wifi import DP_ROTATION_SPEED, DP_TIMER

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BlissConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    coordinator = entry.runtime_data
    if not isinstance(coordinator, WifiCoordinator):
        return
    entities: list[NumberEntity] = []
    if DP_ROTATION_SPEED in coordinator.data:
        entities.append(WifiRotationSpeed(coordinator))
    if DP_TIMER in coordinator.data:
        entities.append(WifiOffTimer(coordinator))
    async_add_entities(entities)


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
