"""Scene and theme selects."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .ble import SCENE_IDS, SCENES
from .coordinator import BleCoordinator, BlissConfigEntry, WifiCoordinator
from .entity import BleEntity, WifiEntity
from .wifi import DP_MODE, DP_POWER, DP_THEME, MODE_SCENE, THEME_NAMES, THEMES

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BlissConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selects."""
    coordinator = entry.runtime_data
    if isinstance(coordinator, BleCoordinator):
        async_add_entities([BleSceneSelect(coordinator)])
    elif DP_MODE in coordinator.data:
        async_add_entities([WifiThemeSelect(coordinator)])


class BleSceneSelect(BleEntity, SelectEntity):
    """Scene of a Bluetooth projector."""

    _attr_translation_key = "scene"
    _attr_icon = "mdi:star-shooting"
    _attr_options = list(SCENE_IDS)

    def __init__(self, coordinator: BleCoordinator) -> None:
        """Initialise the select."""
        super().__init__(coordinator, "scene")

    @property
    def current_option(self) -> str | None:
        """Return the running scene."""
        return SCENES.get(self.state_data.scene or 0)

    async def async_select_option(self, option: str) -> None:
        """Run a scene, turning the projector on if needed."""
        await self.coordinator.async_apply(
            self.projector.turn_on(scene=SCENE_IDS[option])
        )


class WifiThemeSelect(WifiEntity, SelectEntity):
    """Theme of a Wi-Fi projector."""

    _attr_translation_key = "theme"
    _attr_icon = "mdi:star-shooting"
    _attr_options = list(THEMES)

    def __init__(self, coordinator: WifiCoordinator) -> None:
        """Initialise the select."""
        super().__init__(coordinator, "theme")

    @property
    def current_option(self) -> str | None:
        """Return the running theme."""
        if self.dp(DP_MODE) != MODE_SCENE:
            return None
        return THEME_NAMES.get(self.dp(DP_THEME))

    async def async_select_option(self, option: str) -> None:
        """Run a theme, turning the projector on if needed."""
        await self.coordinator.async_write(
            {DP_POWER: True, DP_MODE: MODE_SCENE, DP_THEME: THEMES[option]}
        )
