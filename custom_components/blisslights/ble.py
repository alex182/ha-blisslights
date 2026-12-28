"""Client for the Bluetooth projectors (Sky Lite 2.0 generation)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
import logging
import os
import time
from typing import Any

from bleak.exc import BleakError

from . import telink
from .trace import Trace, short_address

_LOGGER = logging.getLogger(__name__)

_UUID = "00010203-0405-0607-0809-0a0b0c0d{}"
CHAR_NOTIFY = _UUID.format("1911")
CHAR_COMMAND = _UUID.format("1912")
CHAR_PAIR = _UUID.format("1914")

# 0x0000 is "the node I am connected to", so other lights on the mesh that the
# app may have created are left alone.
MESH_ADDRESS = 0x0000

CMD_SCENE = 0x41
CMD_MOTOR = 0x42
CMD_BRIGHTNESS = 0x43
CMD_QUERY = 0x44
CMD_MANUAL = 0x47
CMD_READ = 0x48
QUERY_FIRMWARE = 0xFB
QUERY_TYPE = 0xFD
QUERY_CONFIG = 0xFF

DEVICE_TYPE_STRIP = 5
MAX_LEVEL = 3

SCENES: dict[int, str] = {
    1: "Stars against nebula",
    2: "Fading",
    3: "Stars",
    4: "Nebula",
    5: "Ocean",
    6: "Space",
    8: "Sunrise",
    9: "RGB auto",
}
SCENE_IDS = {name: scene for scene, name in SCENES.items()}

RESPONSE_TIMEOUT = 4.0
IDLE_DISCONNECT = 15.0
SETTLE_DELAY = 0.3
SETTLE_ATTEMPTS = 5

_BLE_ERRORS = (BleakError, TimeoutError, OSError, EOFError)

COMMAND_NAMES = {
    CMD_SCENE: "power/scene",
    CMD_MOTOR: "rotation",
    CMD_BRIGHTNESS: "brightness",
    CMD_QUERY: "query",
    CMD_MANUAL: "manual",
    CMD_READ: "read",
}


def describe(params: bytes) -> str:
    """Name a command for the log."""
    name = COMMAND_NAMES.get(params[0], f"0x{params[0]:02x}") if params else "empty"
    return f"{name} {params.hex(' ')}"

type Connect = Callable[[Callable[[Any], None]], Awaitable[Any]]


class BlissBleError(Exception):
    """The projector could not be reached or did not answer."""


class BlissBleAuthError(BlissBleError):
    """The projector rejected the mesh name or password."""


class BlissBleOffError(BlissBleError):
    """The command only works while the projector is on."""


@dataclass(frozen=True)
class Channels:
    """What the projector is outputting, in protocol order."""

    red: int = 0
    green: int = 0
    blue: int = 0
    laser: int = 0
    motor: int = 0
    level: int = 0
    fade: int = 0

    @property
    def lit(self) -> bool:
        """The projector reads back zeros while it is off."""
        return bool(self.red or self.green or self.blue or self.laser)

    def command(self) -> bytes:
        """Encode as a manual-control command."""
        return bytes(
            (
                CMD_MANUAL,
                self.red,
                self.green,
                self.blue,
                self.laser,
                self.motor,
                self.level,
                self.fade,
            )
        )


# Used only if a colour is set before the projector has ever been seen lit.
FALLBACK_CHANNELS = Channels(255, 255, 255, 255, 255, MAX_LEVEL, 0)


@dataclass(frozen=True)
class BleState:
    """Projector state."""

    channels: Channels
    scene: int | None = None


class TelinkSession:
    """A logged-in connection, reused while busy and dropped when idle."""

    def __init__(
        self,
        address: str,
        mesh_name: str,
        password: str,
        connect: Connect,
        trace: Trace | None = None,
    ) -> None:
        """Initialise the session."""
        self.trace = trace or Trace(_LOGGER, short_address(address))
        self._mac = telink.mac_bytes(address)
        self._login_key = telink.login_key(mesh_name, password)
        self._connect = connect
        self._lock = asyncio.Lock()
        self._client: Any = None
        self._key: bytes | None = None
        self._replies: asyncio.Queue[bytes] = asyncio.Queue()
        self._sequence = int(time.time() * 1000) & 0xFFFFFF
        self._idle_timer: asyncio.TimerHandle | None = None
        self._idle_task: asyncio.Task[None] | None = None

    async def command(self, params: bytes, *, retry: bool = True) -> None:
        """Send a command that needs no answer."""
        await self._exchange(params, None, retry)

    async def query(self, params: bytes, prefix: bytes) -> bytes | None:
        """Send a command and return the reply that starts with prefix."""
        return await self._exchange(params, prefix)

    async def close(self) -> None:
        """Disconnect."""
        async with self._lock:
            await self._drop()

    async def _exchange(
        self, params: bytes, prefix: bytes | None, retry: bool = True
    ) -> bytes | None:
        async with self._lock:
            self._cancel_idle()
            try:
                reused = self._key is not None
                try:
                    return await self._attempt(params, prefix)
                except _BLE_ERRORS as err:
                    await self._drop()
                    if not reused or not retry:
                        raise self._failed(params, err) from err
                    self.trace.event(
                        "Connection was stale (%s: %s), reconnecting",
                        type(err).__name__,
                        err,
                        count="reconnects",
                    )
                try:
                    return await self._attempt(params, prefix)
                except _BLE_ERRORS as err:
                    await self._drop()
                    raise self._failed(params, err) from err
            finally:
                if self._client is not None:
                    self._idle_timer = asyncio.get_running_loop().call_later(
                        IDLE_DISCONNECT, self._start_idle_disconnect
                    )

    def _failed(self, params: bytes, err: BaseException) -> BlissBleError:
        self.trace.event(
            "%s failed: %s: %s",
            describe(params),
            type(err).__name__,
            err,
            level=logging.WARNING,
            count="errors",
        )
        return BlissBleError(f"Bluetooth error: {err or type(err).__name__}")

    async def _attempt(self, params: bytes, prefix: bytes | None) -> bytes | None:
        if self._client is None or self._key is None:
            await self._login()
        assert self._key is not None
        while not self._replies.empty():
            self._replies.get_nowait()
        self._sequence = (self._sequence + 1) & 0xFFFFFF
        packet = telink.encode_command(
            self._key, self._mac, self._sequence, MESH_ADDRESS, params
        )
        self.trace.event(
            "-> #%d %s", self._sequence, describe(params), count="commands"
        )
        await self._client.write_gatt_char(CHAR_COMMAND, packet, response=True)
        if prefix is None:
            return None
        started = time.monotonic()
        try:
            async with asyncio.timeout(RESPONSE_TIMEOUT):
                while True:
                    reply = await self._replies.get()
                    if reply.startswith(prefix):
                        self.trace.event(
                            "<- %s (%d ms)",
                            reply.hex(" "),
                            (time.monotonic() - started) * 1000,
                        )
                        return reply
                    self.trace.event("<- %s (not the awaited reply)", reply.hex(" "))
        except TimeoutError:
            if self._key is None:
                raise BleakError("Disconnected while waiting for a reply") from None
            self.trace.event(
                "No reply to %s within %.1f s",
                describe(params),
                RESPONSE_TIMEOUT,
                level=logging.INFO,
                count="timeouts",
            )
            return None

    async def _login(self) -> None:
        await self._drop()
        self.trace.event("Connecting", count="connections")
        started = time.monotonic()
        client = await self._connect(self._on_disconnect)
        self.trace.event("Connected in %d ms", (time.monotonic() - started) * 1000)
        try:
            await client.start_notify(CHAR_NOTIFY, self._on_notify)
            app_rand = os.urandom(8)
            await client.write_gatt_char(
                CHAR_PAIR,
                telink.login_request(self._login_key, app_rand),
                response=True,
            )
            response = bytes(await client.read_gatt_char(CHAR_PAIR))
            key = telink.session_key(self._login_key, app_rand, response)
            if key is None:
                self.trace.event(
                    "Login refused (reply opcode 0x%02x, %d bytes): wrong mesh name "
                    "or password",
                    response[0] if response else 0,
                    len(response),
                    level=logging.WARNING,
                    count="login_refused",
                )
                raise BlissBleAuthError("The projector rejected the mesh credentials")
            self.trace.event("Logged in", count="logins")
            self._client, self._key = client, key
            # The app does this too. Some firmware only starts notifying after
            # it, and firmware that doesn't need it may refuse the write.
            try:
                await client.write_gatt_char(CHAR_NOTIFY, b"\x01", response=True)
            except BleakError as err:
                self.trace.event("Notify enable write refused: %s", err)
        except BaseException:
            self._client = self._key = None
            await self._disconnect(client)
            raise

    def _on_notify(self, _characteristic: Any, data: bytearray) -> None:
        if self._key is None:
            return
        reply = telink.decode_notification(self._key, self._mac, bytes(data))
        if reply is None:
            self.trace.event(
                "Ignored a %d-byte notification that did not decode",
                len(data),
                count="bad_notifications",
            )
            return
        self._replies.put_nowait(reply)

    def _on_disconnect(self, client: Any) -> None:
        if client is self._client:
            self.trace.event(
                "Projector dropped the connection", count="unexpected_disconnects"
            )
            self._client = self._key = None

    async def _drop(self) -> None:
        self._cancel_idle()
        client, self._client, self._key = self._client, None, None
        if client is not None:
            await self._disconnect(client)

    @staticmethod
    async def _disconnect(client: Any) -> None:
        try:
            await client.disconnect()
        except _BLE_ERRORS as err:
            _LOGGER.debug("Ignoring disconnect error: %s", err)


    def _cancel_idle(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def _start_idle_disconnect(self) -> None:
        self._idle_timer = None
        self._idle_task = asyncio.get_running_loop().create_task(
            self._idle_disconnect()
        )

    async def _idle_disconnect(self) -> None:
        if self._lock.locked():
            return  # In use again; that exchange sets a new timer.
        async with self._lock:
            if self._client is not None:
                self.trace.event("Disconnecting after %d s idle", IDLE_DISCONNECT)
            await self._drop()


class SkyLite:
    """High-level control of one Bluetooth projector."""

    def __init__(self, session: TelinkSession) -> None:
        """Initialise the projector."""
        self._session = session
        self.trace = session.trace
        self._lock = asyncio.Lock()
        self._last_lit: Channels | None = None
        self._last_laser = 255
        self._last_fade = 1
        self._last_motor = 255
        self._scene: int | None = None
        # A colour set by hand replaces the scene on the projector, but it
        # keeps reporting the old scene id. Remember which one is stale.
        self._stale_scene: int | None = None
        self.device_type: int | None = None
        self.firmware: str | None = None

    async def close(self) -> None:
        """Disconnect."""
        await self._session.close()

    @property
    def last_lit(self) -> Channels | None:
        """Return the channels the last time anything was lit."""
        return self._last_lit

    async def identify(self) -> None:
        """Read the device type and firmware version once."""
        async with self._lock:
            if self.device_type is None:
                prefix = bytes((CMD_QUERY, QUERY_TYPE))
                if reply := await self._session.query(prefix, prefix):
                    self.device_type = reply[2]
            if self.firmware is None:
                prefix = bytes((CMD_QUERY, QUERY_FIRMWARE))
                if reply := await self._session.query(prefix, prefix):
                    text = reply[2:].split(b"\x00")[0]
                    self.firmware = text.decode("ascii", "replace").strip() or None
            self.trace.event(
                "Device type %s, firmware %s", self.device_type, self.firmware
            )

    async def read(self) -> BleState:
        """Read the full state."""
        async with self._lock:
            channels = await self._read_channels()
            if channels is None:
                raise BlissBleError("The projector did not answer")
            prefix = bytes((CMD_QUERY, QUERY_CONFIG))
            if config := await self._session.query(prefix, prefix):
                self._scene = config[7]
                if self._scene != self._stale_scene:
                    self._stale_scene = None
            state = self._state(channels)
            self.trace.event("State %s, scene %s", channels, state.scene)
            return state

    async def turn_on(
        self,
        *,
        rgb: tuple[int, int, int] | None = None,
        level: int | None = None,
        scene: int | None = None,
    ) -> BleState:
        """Turn on, optionally with a scene, colour and brightness level."""
        async with self._lock:
            self.trace.event("Turn on: rgb=%s level=%s scene=%s", rgb, level, scene)
            channels = await self._read_channels() or Channels()
            if not channels.lit:
                await self._session.command(bytes((CMD_SCENE, 1, 1)))
                channels = await self._wait_until_lit()
            if scene is not None:
                await self._session.command(bytes((CMD_SCENE, scene, 0)))
                self._scene, self._stale_scene = scene, None
                channels = await self._wait_until_lit()
            if rgb is not None:
                channels = replace(
                    channels,
                    red=rgb[0],
                    green=rgb[1],
                    blue=rgb[2],
                    level=level or channels.level,
                )
                await self._send_manual(channels)
            elif level is not None:
                channels = await self._set_one(CMD_BRIGHTNESS, channels, "level", level)
            return self._state(channels)

    async def turn_off(self) -> BleState:
        """Turn off."""
        async with self._lock:
            # "Off" sent to a projector that is already off turns it ON, so
            # never send it without checking first.
            channels = await self._read_channels()
            if channels is None:
                raise BlissBleError("The projector did not answer")
            self.trace.event("Turn off: projector is %s", "lit" if channels.lit else "off")
            if channels.lit:
                # No retry either: if the first one did arrive, a second would
                # turn it back on.
                await self._session.command(bytes((CMD_SCENE, 0, 1)), retry=False)
            return self._state(Channels(level=channels.level))

    async def set_rotation(self, on: bool) -> BleState:
        """Start the motor at its last speed, or stop it."""
        if on and self._last_motor != 255:
            return await self.adjust(motor=self._last_motor)
        # Full speed and stopped have their own command, which keeps a scene going.
        async with self._lock:
            channels = await self._read_lit()
            return self._state(
                await self._set_one(CMD_MOTOR, channels, "motor", 255 if on else 0)
            )

    async def set_laser(self, on: bool) -> BleState:
        """Turn the laser stars on or off."""
        return await self.adjust(laser=self._last_laser if on else 0)

    async def set_fading(self, on: bool) -> BleState:
        """Turn fading (breathing) on or off."""
        return await self.adjust(fade=self._last_fade if on else 0)

    async def adjust(self, **changes: int) -> BleState:
        """Change some channels (0-255 each) while lit, keeping the rest."""
        async with self._lock:
            channels = replace(await self._read_lit(), **changes)
            self.trace.event("Adjust %s", changes)
            if not channels.lit:
                raise BlissBleOffError(
                    "That would leave nothing lit; turn the projector off instead"
                )
            await self._send_manual(channels)
            return self._state(channels)

    async def apply_channels(self, target: Channels) -> BleState:
        """Show exactly these channels, turning the projector on if needed."""
        async with self._lock:
            self.trace.event("Apply %s", target)
            current = await self._read_channels() or Channels()
            if not current.lit:
                await self._session.command(bytes((CMD_SCENE, 1, 1)))
                await self._wait_until_lit()
            await self._send_manual(target)
            return self._state(target)

    def _state(self, channels: Channels) -> BleState:
        if channels.lit:
            self._last_lit = channels
        self._last_laser = channels.laser or self._last_laser
        self._last_fade = channels.fade or self._last_fade
        self._last_motor = channels.motor or self._last_motor
        stale = self._scene == self._stale_scene
        return BleState(channels, None if stale else self._scene)

    async def _read_channels(self) -> Channels | None:
        reply = await self._session.query(bytes((CMD_READ,)), bytes((CMD_READ,)))
        return Channels(*reply[1:8]) if reply else None

    async def _read_lit(self) -> Channels:
        channels = await self._read_channels()
        if channels is None:
            raise BlissBleError("The projector did not answer")
        if not channels.lit:
            raise BlissBleOffError("Turn the projector on first")
        return channels

    async def _wait_until_lit(self) -> Channels:
        for _ in range(SETTLE_ATTEMPTS):
            await asyncio.sleep(SETTLE_DELAY)
            channels = await self._read_channels()
            if channels and channels.lit:
                return channels
        self.trace.event(
            "Projector did not report being lit within %.1f s; assuming %s",
            SETTLE_ATTEMPTS * SETTLE_DELAY,
            "its last lit state" if self._last_lit else "full brightness",
            level=logging.WARNING,
        )
        return self._last_lit or FALLBACK_CHANNELS

    async def _send_manual(self, channels: Channels) -> None:
        if self._scene is None:
            # Learn which scene this replaces, so it isn't shown as running.
            prefix = bytes((CMD_QUERY, QUERY_CONFIG))
            if config := await self._session.query(prefix, prefix):
                self._scene = config[7]
        await self._session.command(channels.command())
        self._stale_scene = self._scene

    async def _set_one(
        self, command: int, channels: Channels, field: str, value: int
    ) -> Channels:
        """Change one value with its own command, which keeps the scene running.

        If the projector doesn't take it, fall back to setting all channels.
        """
        await self._session.command(bytes((command, value)))
        await asyncio.sleep(SETTLE_DELAY)
        current = await self._read_channels()
        if current and current.lit:
            channels = current
        actual = getattr(channels, field)
        if actual == value or (field == "motor" and bool(actual) == bool(value)):
            return channels
        self.trace.event(
            "%s command had no effect (%s is %s, wanted %s); using manual control",
            COMMAND_NAMES[command],
            field,
            actual,
            value,
            level=logging.INFO,
            count="direct_command_fallbacks",
        )
        channels = replace(channels, **{field: value})
        await self._send_manual(channels)
        return channels
