"""Pairs on made-up prices."""

from datetime import date

import numpy as np
import pandas as pd

from engine.features import pairs


def test_linked_and_opposite_stocks_are_found_and_nothing_after_the_quarter_counts():
    assert pairs.last_quarter_end(date(2027, 1, 1)) == date(2026, 12, 31)
    assert pairs.last_quarter_end(date(2026, 12, 31)) == date(2026, 9, 30)
    days = pd.bdate_range("2025-01-01", "2027-01-15")
    rng = np.random.default_rng(1)
    market, own, other = (rng.normal(0, 0.01, len(days)) for _ in range(3))
    moves = {"NIFTY": market, "A": market + own, "B": market + own + rng.normal(0, 0.002, len(days)),
             "C": market - own, "D": market + other}
    closes = pd.DataFrame({k: 100 * np.cumprod(1 + v) for k, v in moves.items()}, index=days)
    found = pairs.find(closes, "NIFTY", date(2026, 12, 31))
    assert found["to"] == "2026-12-31" and len(found["quarters"]) == 8
    assert {found["together"][0]["a"], found["together"][0]["b"]} == {"A", "B"}
    assert "C" in (found["opposite"][0]["a"], found["opposite"][0]["b"]) and found["opposite"][0]["typical"] < -0.8
    assert found["by_stock"]["A"]["against"][0][0] == "C"
    assert pairs.find(closes.iloc[-200:], "NIFTY", date(2026, 12, 31)) is None
