import random
from datetime import date, timedelta

from engine import config
from engine.backtest import weights
from engine.ingest.store import Store

CONFIG = config.load()
RULES = CONFIG["strategies"]["weights"]


def test_weight_needs_a_gap_bigger_than_chance():
    assert weights.weight({"spread": 1.5, "error": 0.2}, RULES) == 2
    assert weights.weight({"spread": -0.5, "error": 0.1}, RULES) == -1
    assert weights.weight({"spread": 1.5, "error": 1.0}, RULES) == 0
    assert weights.weight({"spread": None, "error": None}, RULES) == 0


def test_gap_and_weighted_score():
    days = [date(2012, 1, 2) + timedelta(days=30 * n) for n in range(6)]
    blank = dict.fromkeys(weights.SIGNALS, 0)
    samples = {d: [{"values": blank | {"trend": 1}, "excess": 2.0 + n / 10, "ahead": 0, "double": {}, "score": 2},
                   {"values": blank | {"trend": -1}, "excess": -1.0, "ahead": 0, "double": {}, "score": -2}]
               for n, d in enumerate(days)}
    found = weights.gap(samples, "trend", days)
    assert found["spread"] > 3 and found["counts"]["up"] == 6
    chosen = dict.fromkeys(weights.SIGNALS, 0) | {"trend": 2, "daily pattern": 1}
    assert weights.weighted({"values": blank | {"trend": 1, "daily pattern": 1}, "double": {"daily pattern": 2}}, chosen) == 4


def test_the_whole_study_runs_on_made_up_prices(monkeypatch):
    random.seed(1)
    days, d = [], date(2010, 1, 4)
    while len(days) < 520:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    halves = [[str(days[220]), str(days[370])], [str(days[371]), str(days[-1])]]
    cfg = CONFIG | {"strategies": CONFIG["strategies"] | {"test": CONFIG["strategies"]["test"] | {"halves": halves}},
                    "backtest": CONFIG["backtest"] | {"start": str(days[220])}}

    def series():
        price, out = 100.0, {k: [] for k in ("date", "open", "high", "low", "close", "volume")}
        for day in days:
            open_, price = price, price * (1 + random.gauss(0.001, 0.02))
            for k, v in zip(out, (day, open_, max(open_, price) * 1.01, min(open_, price) * 0.99, price, random.choice((1e6, 3e6)))):
                out[k].append(v)
        return out

    data = {f"S{n}": series() for n in range(6)}
    monkeypatch.setattr(weights.report, "load", lambda *a: (data, series(), series(), {}))
    monkeypatch.setattr(weights.signals, "candidates", lambda *a: ({}, {day: "up" for day in days}, {}))
    cfg["strategies"]["common"] = cfg["strategies"]["common"] | {"min_median_value_traded_rs": 0}
    cfg["universe"] = cfg["universe"] | {"min_sessions_to_rank": 20}
    lines = weights.test(Store(), cfg, __import__("datetime").datetime(2027, 1, 1), say=lambda line: None)
    text = "\n".join(lines)
    assert "trend: weight" in text and "Combined signal with the new weights" in text
