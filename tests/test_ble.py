"""Bluetooth protocol and client, against a simulated projector."""

import asyncio
import os

from bleak.exc import BleakError
import pytest

from blisslights import ble, telink
from blisslights.ble import BlissBleAuthError, BlissBleOffError, SkyLite, TelinkSession

ADDRESS = "A4:C1:38:11:22:33"
MAC = telink.mac_bytes(ADDRESS)
NAME, PASSWORD = "a0b1c2d3e4f5", "123"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(ble, "SETTLE_DELAY", 0)
    monkeypatch.setattr(ble, "RESPONSE_TIMEOUT", 0.05)


class FakeProjector:
    """Behaves as PROTOCOL.md describes, including the off-turns-on quirk."""

    def __init__(self, direct_commands=True):
        self.on = True
        self.channels = [10, 20, 30, 255, 255, 3, 0]
        self.scene = 1
        self.direct_commands = direct_commands
        self.connections = []
        self.commands = []

    async def connect(self, on_disconnect):
        client = FakeClient(self, on_disconnect)
        self.connections.append(client)
        return client

    def handle(self, params):
        self.commands.append(bytes(params))
        match params[0]:
            case 0x41 if params[2] == 1:
                self.on = bool(params[1]) or not self.on
            case 0x41:
                self.scene = params[1]
                self.channels = [0, 0, 255, 255, 0, 3, 0]
            case 0x42 if self.direct_commands:
                self.channels[4] = params[1]
            case 0x43 if self.direct_commands:
                self.channels[5] = params[1]
            case 0x47:
                self.channels = list(params[1:8])
            case 0x48:
                return bytes([0x48, *(self.channels if self.on else [0] * 7)])
            case 0x44 if params[1] == 0xFF:
                return bytes([0x44, 0xFF, 255, 3, 0, 0, 1, self.scene, 0, 0])
            case 0x44 if params[1] == 0xFD:
                return bytes([0x44, 0xFD, 0x34])
            case 0x44 if params[1] == 0xFB:
                return b"\x44\xfbV001.14"
        return None


class FakeClient:
    def __init__(self, device, on_disconnect):
        self.device = device
        self.on_disconnect = on_disconnect
        self.fail = False
        self.connected = True
        self.login_key = telink.login_key(NAME, PASSWORD)
        self.key = None

    async def start_notify(self, _char, callback):
        self.notify = callback

    async def write_gatt_char(self, char, data, response):
        if self.fail:
            raise BleakError("gone")
        if char == ble.CHAR_PAIR:
            app_rand = bytes(data[1:9])
            if bytes(data) != telink.login_request(self.login_key, app_rand):
                self.answer = bytes([0x0E]) + bytes(16)
                return
            rand = os.urandom(8)
            self.answer = bytes([0x0D]) + telink.login_request(self.login_key, rand)[1:]
            self.key = telink.session_key(self.login_key, app_rand, self.answer)
        elif char == ble.CHAR_COMMAND:
            nonce = MAC[:4] + b"\x01" + data[:3]
            plain = telink._crypt(self.key, nonce, data[5:])
            assert data[3:5] == telink._mic(self.key, nonce, plain)
            assert plain[:5] == b"\x00\x00\xf0\x11\x02"
            if reply := self.device.handle(plain[5:]):
                head = os.urandom(5)
                nonce = MAC[:3] + head
                body = b"\xea\x11\x02" + reply.ljust(10, b"\x00")
                packet = (
                    head
                    + telink._mic(self.key, nonce, body)
                    + telink._crypt(self.key, nonce, body)
                )
                self.notify(None, bytearray(packet))
        else:
            raise BleakError("not permitted")

    async def read_gatt_char(self, _char):
        return self.answer

    async def disconnect(self):
        self.connected = False
        self.on_disconnect(self)


def make(device, password=PASSWORD):
    return SkyLite(TelinkSession(ADDRESS, NAME, password, device.connect))


def run(scenario, **kwargs):
    device = FakeProjector(**kwargs)

    async def main():
        projector = make(device)
        try:
            await scenario(device, projector)
        finally:
            await projector.close()

    asyncio.run(main())


def test_read_uses_one_connection():
    async def scenario(device, projector):
        await projector.identify()
        state = await projector.read()
        assert state.channels.lit and state.scene == 1
        assert (projector.device_type, projector.firmware) == (0x34, "V001.14")
        assert len(device.connections) == 1

    run(scenario)


def test_wrong_password():
    device = FakeProjector()

    async def main():
        with pytest.raises(BlissBleAuthError):
            await make(device, "nope").read()
        assert not device.connections[0].connected

    asyncio.run(main())


def test_off_twice_stays_off():
    async def scenario(device, projector):
        await projector.turn_off()
        assert not device.on
        await projector.turn_off()
        assert not device.on

    run(scenario)


def test_colour_from_off_keeps_laser_and_motor():
    async def scenario(device, projector):
        await projector.turn_off()
        state = await projector.turn_on(rgb=(255, 0, 0), level=2)
        assert device.on
        assert device.channels == [255, 0, 0, 255, 255, 2, 0]
        assert state.scene is None
        assert (await projector.read()).scene is None

    run(scenario)


def test_scene_from_off():
    async def scenario(device, projector):
        await projector.turn_off()
        state = await projector.turn_on(scene=5)
        assert device.on and device.scene == state.scene == 5

    run(scenario)


@pytest.mark.parametrize("direct", [True, False])
def test_rotation_and_brightness(direct):
    async def scenario(device, projector):
        await projector.set_rotation(False)
        await projector.turn_on(level=1)
        assert device.channels == [10, 20, 30, 255, 0, 1, 0]
        used_manual = any(command[0] == 0x47 for command in device.commands)
        assert used_manual is not direct
        assert ((await projector.read()).scene == 1) is direct

    run(scenario, direct_commands=direct)


def test_laser_and_fading():
    async def scenario(device, projector):
        await projector.set_laser(False)
        assert device.channels[3] == 0
        await projector.set_laser(True)
        await projector.set_fading(True)
        assert device.channels == [10, 20, 30, 255, 255, 3, 1]
        await projector.turn_off()
        with pytest.raises(BlissBleOffError):
            await projector.set_laser(True)

    run(scenario)


def test_reconnects_after_a_dead_link():
    async def scenario(device, projector):
        await projector.read()
        device.connections[0].fail = True
        await projector.read()
        assert len(device.connections) == 2

    run(scenario)


def test_off_is_never_sent_twice():
    async def scenario(device, projector):
        await projector.read()
        client = device.connections[0]
        real_write = client.write_gatt_char
        calls = 0

        async def flaky(char, data, response):
            nonlocal calls
            await real_write(char, data, response)
            calls += 1
            if calls == 2:  # The off command arrives, then the link drops.
                raise BleakError("lost")

        client.write_gatt_char = flaky
        with pytest.raises(ble.BlissBleError):
            await projector.turn_off()
        assert not device.on

    run(scenario)


def test_idle_disconnect(monkeypatch):
    monkeypatch.setattr(ble, "IDLE_DISCONNECT", 0.02)

    async def scenario(device, projector):
        await projector.read()
        await asyncio.sleep(0.08)
        assert not device.connections[0].connected
        await projector.read()
        assert len(device.connections) == 2

    run(scenario)


def test_logs_explain_what_happened_without_secrets(caplog):
    caplog.set_level("DEBUG")

    async def scenario(device, projector):
        await projector.identify()
        await projector.turn_off()
        await projector.turn_on(rgb=(1, 2, 3))
        trace = projector.trace.as_dict()
        assert trace["counters"]["logins"] == 1
        assert trace["counters"]["commands"] >= 5
        assert any("Turn off: projector is lit" in line for line in trace["recent_events"])
        assert any("-> #" in line and "manual" in line for line in trace["recent_events"])

    run(scenario)
    text = caplog.text
    assert "Logged in" in text and "<- 48" in text
    login_key = telink.login_key(NAME, PASSWORD)
    for secret in (NAME, login_key.hex(), login_key.hex(" "), ADDRESS):
        assert secret not in text


def test_refused_login_is_logged_as_a_warning(caplog):
    device = FakeProjector()

    async def main():
        projector = make(device, "nope")
        with pytest.raises(BlissBleAuthError):
            await projector.read()
        assert "Login refused" in projector.trace.last_error

    asyncio.run(main())
    assert any(r.levelname == "WARNING" and "Login refused" in r.getMessage() for r in caplog.records)


def test_no_diy_slots_offered():
    assert all(scene < 10 for scene in ble.SCENES)
    assert "DIY 1" not in ble.SCENE_IDS


def test_each_colour_laser_and_fade_speed_set_separately():
    async def scenario(device, projector):
        await projector.adjust(red=128)
        await projector.adjust(laser=64)
        await projector.adjust(fade=200)
        assert device.channels == [128, 20, 30, 64, 255, 3, 200]
        await projector.set_fading(False)
        await projector.set_fading(True)
        assert device.channels[6] == 200  # Back to the speed it had
        with pytest.raises(BlissBleOffError):
            await projector.adjust(red=0, green=0, blue=0, laser=0)

    run(scenario)


def test_own_scene_turns_on_and_shows_exact_values():
    async def scenario(device, projector):
        await projector.turn_off()
        target = ble.Channels(200, 0, 100, 50, 0, 2, 30)
        state = await projector.apply_channels(target)
        assert device.on and device.channels == list(target.command()[1:])
        assert state.channels == target and state.scene is None

    run(scenario)


def test_scene_values_round_trip():
    from blisslights import scenes

    assert [scenes.to_byte(p) for p in (0, 50, 100)] == [0, 128, 255]
    assert [scenes.to_percent(b) for b in (0, 128, 255)] == [0, 50, 100]
    assert all(scenes.to_byte(scenes.to_percent(b)) in (b - 1, b, b + 1) for b in range(256))
    scene = scenes.CustomScene("Calm", {"red": 1, "green": 2, "blue": 3, "laser": 4,
                                        "motor": 0, "level": 1, "fade": 9})
    (loaded,) = scenes.load({"scenes": [scene.as_dict()]})
    assert loaded == scene and loaded.channels() == ble.Channels(1, 2, 3, 4, 0, 1, 9)


def test_rotation_speed_is_kept_when_switched_back_on():
    async def scenario(device, projector):
        await projector.adjust(motor=100)
        assert device.channels[4] == 100
        await projector.set_rotation(False)
        assert device.channels[4] == 0
        await projector.set_rotation(True)
        assert device.channels[4] == 100

    run(scenario)
