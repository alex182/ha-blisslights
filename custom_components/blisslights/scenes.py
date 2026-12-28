"""Your own scenes, kept in the config entry's options.

A scene is a name and the values to set. For Bluetooth projectors the values
are the seven manual-control channels; for Wi-Fi lights they are data points.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .ble import Channels

CONF_SCENES = "scenes"


@dataclass(frozen=True)
class CustomScene:
    """One saved scene."""

    name: str
    values: Mapping[str, Any]

    def as_dict(self) -> dict[str, Any]:
        """Return the form stored in the options."""
        return {"name": self.name, "values": dict(self.values)}

    def channels(self) -> Channels:
        """Return the channels of a Bluetooth scene."""
        return Channels(**self.values)


def load(options: Mapping[str, Any]) -> list[CustomScene]:
    """Read the scenes from the options."""
    return [
        CustomScene(item["name"], item["values"])
        for item in options.get(CONF_SCENES, [])
    ]


def to_byte(percent: float) -> int:
    """Convert 0-100 % to 0-255."""
    return max(0, min(255, round(percent * 255 / 100)))


def to_percent(value: int) -> int:
    """Convert 0-255 to 0-100 %."""
    return round(value * 100 / 255)
