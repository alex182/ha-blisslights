"""Lights."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .ble import MAX_LEVEL, SCENE_IDS
from .coordinator import BleCoordinator, BlissConfigEntry, WifiCoordinator
from .entity import BleEntity, WifiEntity
from .wifi import (
    DP_COLOUR,
    DP_COLOUR_MODE,
    DP_LASER,
    DP_LASER_BRIGHTNESS,
    DP_MODE,
    DP_POWER,
    MODE_COLOUR,
    Colour,
    to_ha_brightness,
    to_tuya_brightness,
)

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BlissConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the lights."""
    coordinator = entry.runtime_data
    if isinstance(coordinator, BleCoordinator):
        async_add_entities([BleProjectorLight(coordinator)])
        return
    entities: list[LightEntity] = []
    if DP_POWER in coordinator.data:
        entities.append(WifiProjectorLight(coordinator))
    if DP_LASER in coordinator.data:
        entities.append(WifiLaserLight(coordinator))
    async_add_entities(entities)


def level_from_brightness(brightness: int) -> int:
    """Map 1-255 onto the projector's low, medium and high."""
    return max(1, min(MAX_LEVEL, round(brightness * MAX_LEVEL / 255)))


class BleProjectorLight(BleEntity, LightEntity):
    """The Bluetooth projector."""

    _attr_name = None
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT

    def __init__(self, coordinator: BleCoordinator) -> None:
        """Initialise the light."""
        super().__init__(coordinator, "light")
        self._attr_effect_list = coordinator.scene_names

    @property
    def is_on(self) -> bool:
        """Return whether anything is lit."""
        return self.state_data.channels.lit

    @property
    def brightness(self) -> int:
        """Return the brightness level on Home Assistant's scale."""
        return round(min(self.state_data.channels.level, MAX_LEVEL) * 255 / MAX_LEVEL)

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        """Return the nebula colour."""
        channels = self.state_data.channels
        return channels.red, channels.green, channels.blue

    @property
    def effect(self) -> str | None:
        """Return the running scene."""
        return self.coordinator.current_scene()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        effect = kwargs.get("effect")
        if effect and effect not in SCENE_IDS:
            await self.coordinator.async_select_scene(effect)
            return
        brightness = kwargs.get("brightness")
        await self.coordinator.async_apply(
            self.projector.turn_on(
                rgb=kwargs.get("rgb_color"),
                level=level_from_brightness(brightness) if brightness else None,
                scene=SCENE_IDS.get(kwargs.get("effect", "")),
            )
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self.coordinator.async_apply(self.projector.turn_off())


class WifiProjectorLight(WifiEntity, LightEntity):
    """The Wi-Fi projector: main power and the nebula cloud."""

    _attr_name = None

    def __init__(self, coordinator: WifiCoordinator) -> None:
        """Initialise the light."""
        super().__init__(coordinator, "light")
        if DP_COLOUR not in coordinator.data:
            self._attr_supported_color_modes = {ColorMode.ONOFF}
        elif DP_COLOUR_MODE in coordinator.data:
            self._attr_supported_color_modes = {ColorMode.HS, ColorMode.WHITE}
        else:
            self._attr_supported_color_modes = {ColorMode.HS}
        if names := coordinator.scene_names:
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = names

    @property
    def _colour(self) -> Colour | None:
        return Colour.decode(self.dp(DP_COLOUR))

    @property
    def is_on(self) -> bool:
        """Return whether the projector is on."""
        return bool(self.dp(DP_POWER))

    @property
    def color_mode(self) -> ColorMode:
        """Return the colour mode."""
        assert self.supported_color_modes
        if ColorMode.ONOFF in self.supported_color_modes:
            return ColorMode.ONOFF
        if self.dp(DP_COLOUR_MODE) is False:
            return ColorMode.WHITE
        return ColorMode.HS

    @property
    def brightness(self) -> int | None:
        """Return the nebula brightness."""
        return colour.brightness if (colour := self._colour) else None

    @property
    def hs_color(self) -> tuple[float, float] | None:
        """Return the nebula colour."""
        return (colour.hue, colour.saturation) if (colour := self._colour) else None

    @property
    def effect(self) -> str | None:
        """Return the running theme or saved scene."""
        return self.coordinator.current_scene()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        if effect := kwargs.get("effect"):
            await self.coordinator.async_select_scene(effect)
            return
        values: dict[str, Any] = {DP_POWER: True}
        hs_color = kwargs.get("hs_color")
        white = kwargs.get("white")
        brightness = kwargs.get("brightness")
        if hs_color or white is not None or brightness is not None:
            current = self._colour or Colour(0, 0, 255)
            hue, saturation = hs_color or (current.hue, current.saturation)
            colour = Colour(hue, saturation, white or brightness or current.brightness)
            values[DP_COLOUR] = colour.encode()
            if DP_COLOUR_MODE in self.coordinator.data:
                # The light ignores a colour unless this is on.
                in_colour = hs_color is not None or (
                    white is None and self.color_mode is ColorMode.HS
                )
                values[DP_COLOUR_MODE] = in_colour
            if DP_MODE in self.coordinator.data:
                values[DP_MODE] = MODE_COLOUR
        await self.coordinator.async_write(values)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self.coordinator.async_write({DP_POWER: False})


class WifiLaserLight(WifiEntity, LightEntity):
    """The laser stars of a Wi-Fi projector."""

    _attr_translation_key = "laser"
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, coordinator: WifiCoordinator) -> None:
        """Initialise the light."""
        super().__init__(coordinator, "laser")

    @property
    def is_on(self) -> bool:
        """Return whether the stars are on."""
        return bool(self.dp(DP_POWER)) and bool(self.dp(DP_LASER))

    @property
    def brightness(self) -> int | None:
        """Return the star brightness."""
        value = self.dp(DP_LASER_BRIGHTNESS)
        return to_ha_brightness(value) if isinstance(value, int) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the stars on, and the projector with them if needed."""
        values: dict[str, Any] = {DP_LASER: True}
        if not self.dp(DP_POWER):
            values[DP_POWER] = True
        if (brightness := kwargs.get("brightness")) is not None:
            values[DP_LASER_BRIGHTNESS] = to_tuya_brightness(brightness)
        await self.coordinator.async_write(values)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the stars off."""
        await self.coordinator.async_write({DP_LASER: False})
