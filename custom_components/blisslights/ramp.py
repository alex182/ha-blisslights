"""Gradual brightness changes, as used for wake-up and wind-down.

A ramp scales a look (the colour and laser levels) by a factor that moves in
equal steps from a start to an end value. A factor of 0 means off.
"""

from __future__ import annotations

from dataclasses import replace

from .ble import Channels

MAX_STEPS = 100


def factors(start: float, end: float, duration: float, interval: float) -> list[float]:
    """Return the factor for each step, ending exactly at end."""
    steps = max(1, min(MAX_STEPS, round(duration / interval)))
    return [start + (end - start) * step / steps for step in range(1, steps + 1)]


def _scale(value: int, factor: float) -> int:
    if value == 0 or factor <= 0:
        return 0
    # Never round a part that is on down to off.
    return max(1, min(255, round(value * factor)))


def scale_channels(base: Channels, factor: float) -> Channels:
    """Dim or brighten the colours and laser; keep rotation, level and fading."""
    return replace(
        base,
        red=_scale(base.red, factor),
        green=_scale(base.green, factor),
        blue=_scale(base.blue, factor),
        laser=_scale(base.laser, factor),
    )


def scale_level(value: int, factor: float, low: int, high: int) -> int:
    """Scale a Wi-Fi brightness value, staying inside the light's range."""
    return max(low, min(high, round(value * factor)))
