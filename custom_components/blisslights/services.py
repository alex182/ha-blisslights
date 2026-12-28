"""Actions for automations: save and delete scenes, and brightness ramps."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .const import DOMAIN
from .coordinator import BleCoordinator, WifiCoordinator
from .scenes import CONF_SCENES, CustomScene, check_name, with_scene
from .schema import vol

try:
    from homeassistant.helpers.target import (
        TargetSelection,
        async_extract_referenced_entity_ids,
    )

    def _referenced(hass: HomeAssistant, call: ServiceCall) -> Any:
        return async_extract_referenced_entity_ids(hass, TargetSelection(call.data))

except ImportError:  # Older Home Assistant
    from homeassistant.helpers.service import (  # type: ignore[attr-defined,no-redef]
        async_extract_referenced_entity_ids,
    )

    def _referenced(hass: HomeAssistant, call: ServiceCall) -> Any:
        return async_extract_referenced_entity_ids(hass, call)

SERVICE_SAVE_SCENE = "save_scene"
SERVICE_DELETE_SCENE = "delete_scene"
SERVICE_RAMP = "ramp"

ATTR_NAME = "name"
ATTR_REPLACE = "replace"
ATTR_DURATION = "duration"
ATTR_BRIGHTNESS = "brightness"
ATTR_SCENE = "scene"

SAVE_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Required(ATTR_NAME): cv.string,
        vol.Optional(ATTR_REPLACE, default=False): cv.boolean,
    }
)
DELETE_SCHEMA = cv.make_entity_service_schema({vol.Required(ATTR_NAME): cv.string})
RAMP_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Required(ATTR_DURATION): vol.All(
            cv.positive_time_period, vol.Range(max=timedelta(hours=12))
        ),
        vol.Optional(ATTR_BRIGHTNESS, default=100): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=100)
        ),
        vol.Optional(ATTR_SCENE): cv.string,
    }
)


def _error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _targets(
    hass: HomeAssistant, call: ServiceCall
) -> list[tuple[Any, BleCoordinator | WifiCoordinator]]:
    """Return each targeted light's entry and coordinator, once per light."""
    selected = _referenced(hass, call)
    registry = er.async_get(hass)
    found: dict[str, tuple[Any, BleCoordinator | WifiCoordinator]] = {}
    for entity_id in selected.referenced | selected.indirectly_referenced:
        entity = registry.async_get(entity_id)
        if entity is None or entity.platform != DOMAIN or not entity.config_entry_id:
            continue
        entry = hass.config_entries.async_get_entry(entity.config_entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            raise _error("not_loaded")
        found[entry.entry_id] = (entry, entry.runtime_data)
    if not found:
        raise _error("no_target")
    return list(found.values())


def _store(hass: HomeAssistant, entry: Any, scenes: list[CustomScene]) -> None:
    # The entry reloads itself when its options change.
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.options, CONF_SCENES: [s.as_dict() for s in scenes]},
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    async def save_scene(call: ServiceCall) -> None:
        name = call.data[ATTR_NAME].strip()
        for entry, coordinator in _targets(hass, call):
            if (values := coordinator.capture_scene()) is None:
                raise _error("light_off")
            if error := check_name(
                name,
                coordinator.builtin_scenes,
                coordinator.custom_scenes,
                replace=call.data[ATTR_REPLACE],
            ):
                raise _error(error, name=name)
            scene = CustomScene(name, values)
            coordinator.trace.event("Saved scene %s: %s", name, values)
            _store(hass, entry, with_scene(coordinator.custom_scenes, scene))

    async def delete_scene(call: ServiceCall) -> None:
        name = call.data[ATTR_NAME].strip()
        for entry, coordinator in _targets(hass, call):
            if coordinator.custom_scene(name) is None:
                raise _error("unknown_scene", name=name)
            coordinator.trace.event("Deleted scene %s", name)
            _store(
                hass,
                entry,
                [s for s in coordinator.custom_scenes if s.name != name],
            )

    async def start_ramp(call: ServiceCall) -> None:
        for _entry, coordinator in _targets(hass, call):
            await coordinator.async_ramp(
                call.data[ATTR_DURATION].total_seconds(),
                call.data[ATTR_BRIGHTNESS],
                call.data.get(ATTR_SCENE),
            )

    hass.services.async_register(DOMAIN, SERVICE_SAVE_SCENE, save_scene, SAVE_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_DELETE_SCENE, delete_scene, DELETE_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_RAMP, start_ramp, RAMP_SCHEMA)
