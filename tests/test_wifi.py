"""Wi-Fi client, against a simulated Tuya library."""

import types

import pytest

pytest.importorskip("tinytuya")

from blisslights import wifi  # noqa: E402


class FakeDevice:
    results = []
    created = []

    def __init__(self, *args, **kwargs):
        self.version = kwargs["version"]
        self.closed = False
        FakeDevice.created.append(self)

    def status(self):
        return FakeDevice.results.pop(0)

    def set_multiple_values(self, _values):
        return FakeDevice.results.pop(0)

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeDevice.results, FakeDevice.created = [], []
    monkeypatch.setattr(wifi, "tinytuya", types.SimpleNamespace(Device=FakeDevice))


def test_colour_round_trip():
    assert wifi.Colour(330, 100, 255).encode() == "014a03e803e8"
    assert wifi.Colour.decode("014a03e803e8") == wifi.Colour(330, 100, 255)
    assert wifi.Colour(0, 0, 1).encode().endswith("000a")
    assert wifi.Colour.decode("junk") is None


def test_partial_updates_are_merged():
    FakeDevice.results = [{"dps": {"20": True, "62": 5}}, None, {"dps": {"62": 9}}]
    projector = wifi.TuyaProjector("host", "id", "key", "3.5")
    projector.read()
    assert projector.write({"20": False}) == {"20": False, "62": 5}
    assert projector.read() == {"20": False, "62": 9}


def test_probe_tries_older_protocols():
    FakeDevice.results = [{"Error": "x", "Err": "914"}, {"dps": {"20": True}}]
    assert wifi.probe("host", "id", "key") == ("host", "3.4", {"20": True})
    assert all(device.closed for device in FakeDevice.created)


def test_wrong_key_is_reported_as_such():
    FakeDevice.results = [
        {"Error": "x", "Err": "914"},
        {"Error": "x", "Err": "901"},
        {"Error": "x", "Err": "901"},
    ]
    with pytest.raises(wifi.BlissWifiAuthError):
        wifi.probe("host", "id", "key")
