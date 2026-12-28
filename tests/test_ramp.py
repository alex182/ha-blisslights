"""Ramp steps and scaling."""

from blisslights import ramp, scenes
from blisslights.ble import Channels


def test_factors_end_exactly_and_respect_the_step_limit():
    steps = ramp.factors(0.0, 1.0, 600, 2.0)
    assert len(steps) == 100 and steps[-1] == 1.0 and steps[0] > 0
    down = ramp.factors(1.0, 0.0, 10, 2.0)
    assert len(down) == 5 and down[-1] == 0.0
    assert ramp.factors(0.5, 0.5, 1, 2.0) == [0.5]


def test_scaling_keeps_parts_on_and_leaves_rotation_alone():
    base = Channels(200, 0, 40, 255, 128, 3, 9)
    dim = ramp.scale_channels(base, 0.01)
    assert dim == Channels(2, 0, 1, 3, 128, 3, 9)
    assert dim.lit
    assert ramp.scale_channels(base, 1.0) == base
    assert ramp.scale_level(500, 0.001, 10, 1000) == 10


def test_scene_names():
    saved = [scenes.CustomScene("Calm", {})]
    assert scenes.check_name("  ", [], saved) == "name_missing"
    assert scenes.check_name("ocean", ["Ocean"], saved) == "name_taken"
    assert scenes.check_name("calm", [], saved) == "name_taken"
    assert scenes.check_name("calm", [], saved, replace=True) is None
    assert scenes.check_name("Ocean", ["Ocean"], saved, replace=True) == "name_taken"
    updated = scenes.with_scene(saved, scenes.CustomScene("CALM", {"red": 1}))
    assert [s.name for s in updated] == ["CALM"]
