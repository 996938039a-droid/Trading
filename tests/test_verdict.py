"""The combined signal, on made-up prices."""

from datetime import date, datetime, timedelta

from engine import config
from engine.backtest import verdict as study
from engine.strategies import verdict

CONFIG = config.load()


def rows(closes):
    first = date(2025, 1, 1)
    return [[first + timedelta(n), c, c + 1, c - 1, c, 100] for n, c in enumerate(closes)]


def test_a_steady_rise_in_a_rising_market_counts_in_favour_and_a_fall_against():
    up = verdict.read(rows(range(100, 360)), date(2025, 9, 18), [100.0] * 100, CONFIG)
    assert sum(p for p, _ in up) >= 3 and any("Uptrend" in t for _, t in up)
    down = verdict.read(rows(range(500, 240, -1)), date(2025, 9, 18), [100.0] * 99 + [90.0], CONFIG)
    assert sum(p for p, _ in down) <= -3
    assert verdict.call(down, [], CONFIG)["new"] == "avoid" and verdict.call(down, [], CONFIG)["held"] == "exit"


def test_a_red_flag_beats_any_score():
    good = [(5, "good")]
    assert verdict.call(good, [], CONFIG)["new"] == "buy"
    assert verdict.call(good, ["surveillance list"], CONFIG) | {} and verdict.call(good, ["x"], CONFIG)["new"] == "avoid"


def test_the_past_test_reads_only_candles_up_to_the_day():
    data = {"A": dict(zip(("date", "open", "high", "low", "close", "volume"), map(list, zip(*rows(range(100, 400))))))}
    score = study.Scorer(data, {"date": data["A"]["date"], "close": [100.0] * 300}, CONFIG)
    day = data["A"]["date"][250]
    before = score("A", day)[0]
    assert score.rows("A", day)[-1][0] == day
    data["A"]["close"][251:] = [1.0] * 49
    score.seen.clear()
    assert score("A", day)[0] == before
