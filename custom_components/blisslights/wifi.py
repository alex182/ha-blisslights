"""Client for the Wi-Fi projectors (Sky Lite Evolve and other BlissHome lights).

BlissHome is a rebranded Tuya app and the lights run Tuya firmware, so they are
controlled over the local Tuya protocol. All methods here block; call them from
an executor.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading
from typing import Any

import tinytuya

from .trace import SecretFilter, Trace, short_address

_LOGGER = logging.getLogger(__name__)

DP_POWER = "20"
DP_COLOUR = "24"
DP_TIMER = "26"
DP_MODE = "51"
DP_COLOUR_MODE = "52"
DP_LASER = "53"
DP_LASER_BRIGHTNESS = "54"
DP_THEME = "58"
DP_ROTATION = "60"
DP_ROTATION_SPEED = "62"

MODE_COLOUR = "colour"
MODE_MUSIC = "music"
MODE_SCENE = "scene"

THEMES = {"Cosmos": "AAA=", "Sky": "AAE=", "Space": "AAI=", "Ocean": "AAM="}
THEME_NAMES = {blob: name for name, blob in THEMES.items()}
EFFECT_MUSIC = "Music"

KNOWN_PRODUCTS = {"jteg9ktrhbxtiicz": "Sky Lite Evolve"}
PROTOCOLS = ("3.5", "3.4", "3.3")

_ERR_KEY_OR_VERSION = "914"

# tinytuya prints the local key and session keys in its own debug output.
SECRETS = SecretFilter()


class BlissWifiError(Exception):
    """The projector could not be reached or refused a request."""


class BlissWifiAuthError(BlissWifiError):
    """The local key or protocol version is wrong."""


@dataclass(frozen=True)
class Colour:
    """Hue 0-360, saturation 0-100, value 1-255 (Home Assistant's scales)."""

    hue: float
    saturation: float
    brightness: int

    def encode(self) -> str:
        """Encode as the 12 hex digits used by data point 24."""
        return (
            f"{round(self.hue) % 361:04x}"
            f"{round(self.saturation * 10):04x}"
            f"{to_tuya_brightness(self.brightness):04x}"
        )

    @classmethod
    def decode(cls, value: Any) -> Colour | None:
        """Decode data point 24."""
        if not isinstance(value, str) or len(value) != 12:
            return None
        try:
            hue, saturation, level = (int(value[i : i + 4], 16) for i in (0, 4, 8))
        except ValueError:
            return None
        return cls(hue, saturation / 10, to_ha_brightness(level))


def to_tuya_brightness(brightness: int) -> int:
    """Convert 1-255 to 10-1000."""
    return max(10, min(1000, round(brightness * 1000 / 255)))


def to_ha_brightness(value: int) -> int:
    """Convert 10-1000 to 1-255."""
    return max(1, min(255, round(value * 255 / 1000)))


class TuyaProjector:
    """One projector on the local network."""

    def __init__(self, host: str, device_id: str, local_key: str, protocol: str) -> None:
        """Initialise without connecting."""
        self.host = host
        self.protocol = protocol
        self.trace = Trace(_LOGGER, short_address(device_id))
        SECRETS.add(local_key)
        SECRETS.attach("tinytuya")
        self._device_id = device_id
        self._local_key = local_key
        self._device: tinytuya.Device | None = None
        self._lock = threading.Lock()
        self._dps: dict[str, Any] = {}

    def read(self) -> dict[str, Any]:
        """Read all data points."""
        with self._lock:
            before = dict(self._dps)
            result = self._call("status")
            self.trace.counters["polls"] += 1
            if self._dps != before:
                changed = {k: v for k, v in self._dps.items() if before.get(k) != v}
                self.trace.event("<- changed %s", changed)
            if not self._dps:
                raise BlissWifiError(f"The projector returned no data: {result}")
            return dict(self._dps)

    def write(self, values: dict[str, Any]) -> dict[str, Any]:
        """Set data points and return the expected state."""
        with self._lock:
            self.trace.event("-> set %s", values, count="writes")
            self._call("set_multiple_values", values)
            self._dps.update(values)
            return dict(self._dps)

    def close(self) -> None:
        """Close the connection."""
        with self._lock:
            self._close()

    def _close(self) -> None:
        if self._device is not None:
            self._device.close()
            self._device = None

    def _call(self, method: str, *args: Any) -> Any:
        if self._device is None:
            self.trace.event(
                "Connecting to %s with protocol %s", self.host, self.protocol,
                count="connections",
            )
            self._device = tinytuya.Device(
                self._device_id,
                self.host,
                self._local_key,
                version=float(self.protocol),
                persist=True,
                connection_timeout=5,
                connection_retry_limit=2,
                connection_retry_delay=1,
            )
        try:
            result = getattr(self._device, method)(*args)
        except Exception as err:
            self._close()
            self.trace.event(
                "%s raised %s: %s", method, type(err).__name__, err,
                level=logging.WARNING, count="errors",
            )
            raise BlissWifiError(f"{type(err).__name__}: {err}") from err
        if isinstance(result, dict):
            if code := result.get("Err"):
                self._close()
                error = (
                    BlissWifiAuthError if code == _ERR_KEY_OR_VERSION else BlissWifiError
                )
                self.trace.event(
                    "%s returned error %s: %s", method, code, result.get("Error"),
                    level=logging.WARNING, count="errors",
                )
                raise error(result.get("Error", code))
            # Changes made elsewhere can arrive in place of the answer and hold
            # only the changed points, so merge instead of replacing.
            if isinstance(dps := result.get("dps"), dict):
                self._dps.update(dps)
        return result


def discover(device_id: str) -> tuple[str, str] | None:
    """Find a projector's address and protocol from its network broadcasts."""
    try:
        _LOGGER.debug("Searching the network for %s", short_address(device_id))
        found = tinytuya.find_device(device_id)
    except Exception as err:  # noqa: BLE001 - discovery is best effort
        _LOGGER.debug("Discovery failed: %s", err)
        return None
    if not found or not found.get("ip"):
        _LOGGER.debug("No broadcast from %s", short_address(device_id))
        return None
    _LOGGER.debug("Found at %s, protocol %s", found["ip"], found.get("version"))
    return found["ip"], str(found.get("version") or "")


def probe(
    host: str | None, device_id: str, local_key: str
) -> tuple[str, str, dict[str, Any]]:
    """Connect once and return the address, protocol and data points."""
    protocols = list(PROTOCOLS)
    if not host:
        if (found := discover(device_id)) is None:
            raise BlissWifiError("The projector was not found on the network")
        host, version = found
        if version in protocols:
            protocols = [version]
    error: BlissWifiError | None = None
    for protocol in protocols:
        projector = TuyaProjector(host, device_id, local_key, protocol)
        try:
            return host, protocol, projector.read()
        except BlissWifiError as err:
            _LOGGER.debug("%s: protocol %s failed: %s", host, protocol, err)
            if error is None or isinstance(err, BlissWifiAuthError):
                error = err
        finally:
            projector.close()
    assert error is not None
    raise error
