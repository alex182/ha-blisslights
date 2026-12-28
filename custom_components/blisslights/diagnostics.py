"""Diagnostics: everything needed to debug a problem, without secrets."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS, CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import (
    CONF_DEVICE_ID,
    CONF_LOCAL_KEY,
    CONF_MESH_NAME,
    CONF_MESH_PASSWORD,
    DOMAIN,
)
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
    """Return the diagnostics file."""
    coordinator = entry.runtime_data
    integration = await async_get_integration(hass, DOMAIN)
    result: dict[str, Any] = {
        "integration_version": str(integration.version),
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "last_exception": repr(coordinator.last_exception)
        if coordinator.last_exception
        else None,
        "poll_seconds": coordinator.update_interval.total_seconds()
        if coordinator.update_interval
        else None,
    }
    if isinstance(coordinator, BleCoordinator):
        projector = coordinator.projector
        result["device_type"] = projector.device_type
        result["firmware"] = projector.firmware
        result["state"] = asdict(coordinator.data) if coordinator.data else None
        result["advertisement"] = _advertisement(hass, entry.data[CONF_ADDRESS])
        result["trace"] = projector.trace.as_dict()
    else:
        projector = coordinator.projector
        result["protocol"] = projector.protocol
        result["data_points"] = coordinator.data
        result["trace"] = projector.trace.as_dict()
    return result


def _advertisement(hass: HomeAssistant, address: str) -> dict[str, Any] | None:
    """Describe the last broadcast, which shows range and the adapter used."""
    info = bluetooth.async_last_service_info(hass, address, connectable=False)
    if info is None:
        return None
    return {
        "source": info.source,
        "rssi": info.rssi,
        "connectable": info.connectable,
        "manufacturer_data": {
            str(key): value.hex(" ") for key, value in info.manufacturer_data.items()
        },
        "service_uuids": info.service_uuids,
        "seen_by_connectable_adapter": bluetooth.async_ble_device_from_address(
            hass, address, connectable=True
        )
        is not None,
    }
