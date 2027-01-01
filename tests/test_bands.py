"""The band study on made-up numbers."""

from engine.backtest import bands

C = {"max_stop_pct": 8, "min_stop_atr": 0.5, "support_buffer_pct": 0.5}


def test_band_widths():
    flat = [100.0] * 20
    assert bands.bands(flat, "bollinger", 3) == (100, 100, 100)
    assert bands.bands(flat, "envelope", 3) == (97, 100, 103)
    assert bands.bands(flat[:19], "envelope", 3) is None


def test_each_change_touches_only_its_own_level():
    closes = [100.0] * 19 + [102.0]
    original = lambda *a: {"entry": 101.0, "stop": 95.0, "target": 120.0}
    run = lambda use: bands.swing_levels(original, "envelope", use)(closes, closes, closes, 19, 1.0, C)
    assert run("stop") == {"entry": 101.0, "stop": 100.1 - 100.1 * 0.03, "target": 120.0}
    assert run("target") == {"entry": 101.0, "stop": 95.0, "target": 120.0}       # the top line is too close
    dip = run("dip")
    assert dip["when"] == "below" and dip["entry"] == 100.1 and dip["stop"] < dip["entry"] < dip["target"]
    assert run("skip") is not None
    assert bands.swing_levels(original, "envelope", "skip")([110.0] * 20, [110.0] * 20, [100.0] * 19 + [110.0], 19, 1.0, C) is None
