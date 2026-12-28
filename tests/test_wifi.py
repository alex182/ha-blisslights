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


def test_trace_records_changes_not_every_poll():
    FakeDevice.results = [{"dps": {"20": True}}, {"dps": {"20": True}}, {"dps": {"20": False}}]
    projector = wifi.TuyaProjector("host", "id", "key", "3.5")
    for _ in range(3):
        projector.read()
    trace = projector.trace.as_dict()
    assert trace["counters"]["polls"] == 3
    assert sum("<- changed" in line for line in trace["recent_events"]) == 2


def test_tinytuya_output_never_shows_the_key(caplog):
    import logging

    wifi.TuyaProjector("host", "id", "supersecretkey01", "3.5")
    logger = logging.getLogger("tinytuya.core.XenonDevice")
    caplog.set_level("DEBUG", logger="tinytuya")
    logger.debug("Status request returned an error, local key %r correct?", "supersecretkey01")
    logger.debug("Session key negotiate success! session key: %r", b"abc")
    logger.debug("sending payload with supersecretkey01 inside")
    logger.debug("decoded results={'dps': {'20': True}}")
    assert "supersecretkey01" not in caplog.text
    assert "session key" not in caplog.text
    assert "**REDACTED**" in caplog.text and "decoded results" in caplog.text
