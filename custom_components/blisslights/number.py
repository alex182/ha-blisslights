"""Numbers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from typing import Any

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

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
        async_add_entities(
            [
                *(BleChannel(coordinator, item) for item in BLE_NUMBERS),
                BleSleepTimer(coordinator),
            ]
        )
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


class BleSleepTimer(BleEntity, NumberEntity, RestoreEntity):
    """Turns the projector off after a number of minutes, run by Home Assistant."""

    _attr_translation_key = "sleep_timer"
    _attr_icon = "mdi:timer-outline"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = 1440
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, coordinator: BleCoordinator) -> None:
        """Initialise the timer."""
        super().__init__(coordinator, "sleep_timer")

    async def async_added_to_hass(self) -> None:
        """Pick a running timer back up after a restart, and count it down."""
        await super().async_added_to_hass()
        if (
            self.coordinator.sleep_ends is None
            and (last := await self.async_get_last_state()) is not None
            and (ends := dt_util.parse_datetime(last.attributes.get("ends_at") or ""))
            and ends > dt_util.utcnow()
        ):
            self.coordinator.async_set_sleep(ends)
        self.async_on_remove(
            async_track_time_interval(self.hass, self._tick, timedelta(seconds=30))
        )

    @callback
    def _tick(self, _now: datetime) -> None:
        if self.coordinator.sleep_ends is not None:
            self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Stay usable even when the last poll failed."""
        return True

    @property
    def native_value(self) -> int:
        """Return the minutes left, rounded up; 0 when no timer runs."""
        if (ends := self.coordinator.sleep_ends) is None:
            return 0
        return max(0, math.ceil((ends - dt_util.utcnow()).total_seconds() / 60))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return when the timer ends."""
        ends = self.coordinator.sleep_ends
        return {"ends_at": ends.isoformat() if ends else None}

    async def async_set_native_value(self, value: float) -> None:
        """Start the timer; 0 cancels it."""
        minutes = int(value)
        self.coordinator.async_set_sleep(
            dt_util.utcnow() + timedelta(minutes=minutes) if minutes else None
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
