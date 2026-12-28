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


def check_name(
    name: str,
    builtin: list[str],
    existing: list[CustomScene],
    *,
    replace: bool = False,
) -> str | None:
    """Return an error key if the name can't be used."""
    name = name.strip()
    if not name:
        return "name_missing"
    if name.casefold() in {item.casefold() for item in builtin}:
        return "name_taken"
    if not replace and name.casefold() in {s.name.casefold() for s in existing}:
        return "name_taken"
    return None


def with_scene(existing: list[CustomScene], scene: CustomScene) -> list[CustomScene]:
    """Add a scene, replacing one with the same name."""
    kept = [s for s in existing if s.name.casefold() != scene.name.casefold()]
    return [*kept, scene]
