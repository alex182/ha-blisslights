"""Scene selects: the light's own scenes and the ones you saved."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BleCoordinator, BlissConfigEntry, WifiCoordinator
from .entity import BleEntity, WifiEntity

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
    elif coordinator.scene_names:
        async_add_entities([WifiThemeSelect(coordinator)])


class BleSceneSelect(BleEntity, SelectEntity):
    """Scene of a Bluetooth projector."""

    _attr_translation_key = "scene"
    _attr_icon = "mdi:star-shooting"

    def __init__(self, coordinator: BleCoordinator) -> None:
        """Initialise the select."""
        super().__init__(coordinator, "scene")
        self._attr_options = coordinator.scene_names

    @property
    def current_option(self) -> str | None:
        """Return the scene being shown."""
        return self.coordinator.current_scene()

    async def async_select_option(self, option: str) -> None:
        """Show a scene, turning the projector on if needed."""
        await self.coordinator.async_select_scene(option)


class WifiThemeSelect(WifiEntity, SelectEntity):
    """Theme or saved scene of a Wi-Fi light."""

    _attr_translation_key = "theme"
    _attr_icon = "mdi:star-shooting"

    def __init__(self, coordinator: WifiCoordinator) -> None:
        """Initialise the select."""
        super().__init__(coordinator, "theme")
        self._attr_options = coordinator.scene_names

    @property
    def current_option(self) -> str | None:
        """Return the theme or scene being shown."""
        return self.coordinator.current_scene()

    async def async_select_option(self, option: str) -> None:
        """Show a theme or scene, turning the light on if needed."""
        await self.coordinator.async_select_scene(option)
