"""Diagnostics."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS, CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_DEVICE_ID, CONF_LOCAL_KEY, CONF_MESH_NAME, CONF_MESH_PASSWORD
from .coordinator import BleCoordinator, BlissConfigEntry

TO_REDACT = {
    CONF_ADDRESS,
    CONF_DEVICE_ID,
    CONF_HOST,
    CONF_LOCAL_KEY,
    CONF_MESH_NAME,
    CONF_MESH_PASSWORD,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: BlissConfigEntry
) -> dict[str, Any]:
    """Return what is needed to add support for another model."""
    coordinator = entry.runtime_data
    result: dict[str, Any] = {"entry": async_redact_data(dict(entry.data), TO_REDACT)}
    if isinstance(coordinator, BleCoordinator):
        result["device_type"] = coordinator.projector.device_type
        result["firmware"] = coordinator.projector.firmware
        result["state"] = asdict(coordinator.data)
    else:
        result["data_points"] = coordinator.data
    return result
