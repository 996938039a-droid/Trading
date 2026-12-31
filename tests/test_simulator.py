"""The simulator and risk limits on made-up prices."""

import random
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from engine import config
from engine.backtest import simulate as desk
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.paper import broker, morning
from engine.simulate import calibration, engine, paths

from test_screens import NOW, prices

CONFIG = config.load()
RULES = engine.exits(CONFIG)


def random_bars(seed, count=200, days=20):
    rng = np.random.default_rng(seed)
    history = np.column_stack([1 + rng.normal(0, 0.01, 500), 1.02 + rng.random(500) * 0.01,
                               0.98 - rng.random(500) * 0.01, 1 + rng.normal(0.001, 0.02, 500)])
    history[:, 1] = history[:, [0, 1, 3]].max(axis=1)
    history[:, 2] = history[:, [0, 2, 3]].min(axis=1)
    return paths.prices(paths.draw(history, count, days, 5, rng), 100.0)


@pytest.mark.parametrize("params", [RULES, {"stop_atr": 3, "target_r": 0, "trail_atr": 0, "max_sessions": 15}])
def test_paths_follow_the_same_exit_rules_as_the_desk(params):
    bars = random_bars(1)
    fast = paths.walk(bars, 100.0, 3.0, slip=0.001, **params)
    for n, path in enumerate(bars):
        stop = 100.0 - params["stop_atr"] * 3.0
        entry = path[0][0] * 1.001
        assert fast["taken"][n] == (path[0][0] > stop and entry > stop)
        if not fast["taken"][n]:
            continue
        held = {"stop": stop, "first_stop": stop, "sessions": 0, "atr": 3.0, "last": entry, "high": entry,
                "target": entry + params["target_r"] * (entry - stop) if params["target_r"] else float("inf")}
        for day, row in enumerate(path):
            done = desk.step(held, *row, day == 0, params["max_sessions"], params["trail_atr"])
            if done:
                break
        assert fast["exit"][n] == pytest.approx(done[0] * 0.999), n


def market(store):
    prices(store, "NIFTY 50", 0.5, volume=0)
    prices(store, "INDIA VIX", 0.0, start=15)
    prices(store, "UP", 3.0)
    store.put("pools", [{"pool": "swing", "symbol": "UP", "rank": 1, "median_value": 1e9, "as_of": NOW.date()}])


def test_same_seed_gives_the_same_result():
    store = Store()
    market(store)
    runs = [engine.Simulator(store, CONFIG, utc(NOW)).run("UP", "up", 2000.0, 20.0, 20) for _ in range(2)]
    assert runs[0] == runs[1]
    base = runs[0]["variants"]["same_mood"]
    assert base["p_target"] + base["p_stop"] + base["p_time"] == pytest.approx(1)
    assert base["cvar95"] <= base["ev"]
    assert set(runs[0]["variants"]) == {"same_mood", "all_history", "wilder", "costly"}


def test_no_sample_can_break_a_risk_limit():
    pick_from = random.Random(5)
    for _ in range(3000):
        close = pick_from.uniform(10, 20000)
        atr = close * pick_from.uniform(0.001, 0.15)
        equity = pick_from.uniform(50_000, 5_000_000)
        found = desk.open_position({"close": close, "atr": atr}, close * pick_from.uniform(0.9, 1.1), equity, 0.01,
                                   equity, CONFIG, 2, 2)
        if found:
            assert found["qty"] * found["entry"] <= equity * 0.10 + 1e-6
            assert found["qty"] * (found["entry"] - found["stop"]) <= equity * 0.01 + 1e-6


def test_calibration_ignores_days_after_the_signal():
    bars = {k: [] for k in ("date", "open", "high", "low", "close")}
    rng = np.random.default_rng(3)
    price, day = 100.0, date(2020, 1, 1)
    for _ in range(600):
        price *= 1 + rng.normal(0, 0.02)
        for key, value in zip(bars, (day, price, price * 1.01, price * 0.99, price)):
            bars[key].append(value)
        day += timedelta(days=1)
    moods = {d: "up" for d in bars["date"]}
    cut = bars["date"][400]
    one = calibration.forecast(*paths.ratios(bars), moods, cut, "up", 100.0, 3.0, CONFIG, RULES, 7)
    later = {k: (v if k == "date" else v[:401] + [x * (5 if i % 2 else 1) for i, x in enumerate(v[401:])])
             for k, v in bars.items()}
    assert calibration.forecast(*paths.ratios(later), moods, cut, "up", 100.0, 3.0, CONFIG, RULES, 7) == one
    lines, gap = calibration.table([(0.25, False), (0.25, True), (0.35, False)])
    assert gap == pytest.approx((2 / 3) * 25 + (1 / 3) * 35) and len(lines) == 3


def test_no_new_orders_from_old_prices():
    assert broker.previous_session(date(2027, 1, 27), {"2027-01-26"}) == date(2027, 1, 25)
    assert broker.previous_session(date(2027, 1, 4), set()) == date(2027, 1, 1)


def test_morning_run_waits_for_the_owner_and_never_signs_in():
    class Client:
        answers = [{"ok": False}, {"ok": True, "api": {"ok": True}}]

        def doctor(self):
            return self.answers.pop(0)

    seen = []
    early = lambda: datetime(2027, 1, 1, 7, 0, tzinfo=IST)
    assert morning.wait(Client(), CONFIG, clock=early, sleep=seen.append, say=lambda s: None, notify=lambda: None)
    assert seen == [300]
    Client.answers = [{"ok": False}]
    late = lambda: datetime(2027, 1, 1, 8, 31, tzinfo=IST)
    assert not morning.wait(Client(), CONFIG, clock=late, sleep=seen.append, say=lambda s: None, notify=lambda: None)


def test_calibration_and_scan_output_run_end_to_end(capsys):
    from engine import cli
    from test_backtest import DATA, NIFTY, VIX

    store = Store()
    for symbol, bars in [*DATA.items(), ("NIFTY 50", NIFTY), ("INDIA VIX", VIX)]:
        store.put("candles_day", [{"symbol": symbol, **{k: bars[k][i] for k in bars}, "source": "test",
                                   "published_at": datetime.combine(bars["date"][i], datetime.min.time())}
                                  for i in range(len(bars["date"]))])
    loaded = {**CONFIG, "backtest": {**CONFIG["backtest"], "start": "2019-03-01"}}
    lines = calibration.run(store, loaded, NOW, say=lambda s: None)
    assert any(line.startswith("Verdict:") for line in lines), lines

    scanned = Store()
    market(scanned)
    assert cli.main(["explain", "UP"], client=object(), store=scanned) == 0
    assert cli.main(["scan", "swing"], client=object(), store=scanned) == 0
    print(capsys.readouterr().out)
