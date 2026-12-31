"""Synthetic prices only."""

from datetime import date, datetime, time, timedelta

import pytest

from engine import config
from engine.backtest import charges, costs, experiments, signals, simulate
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.screeners import screen
from engine.screeners.market import Market

CONFIG = config.load()


def weekdays(start, count):
    day, out = start, []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(date(2018, 1, 1), 900)


def walk(seed, drift, volume=1_000_000):
    value, state, b = 500.0, seed, {k: [] for k in ("date", "open", "high", "low", "close", "volume")}
    for day in DAYS:
        state = (state * 1103515245 + 12345) % 2**31
        step = drift + (state / 2**31 - 0.5) * 8
        opened, value = value, max(50, value + step)
        for key, item in zip(b, (day, opened, max(opened, value) + 2, min(opened, value) - 2, value,
                                 volume * (1 + (state % 7 == 0) * 2))):
            b[key].append(item)
    return b


DATA = {f"S{i}": walk(i + 1, (i - 2) * 0.25) for i in range(8)}
NIFTY, VIX = walk(99, 0.3), walk(7, 0.0)


def cut(bars, end):
    keep = sum(d <= end for d in bars["date"])
    return {k: v[:keep] for k, v in bars.items()}


def run(end=None):
    data = {s: cut(b, end) if end else b for s, b in DATA.items()}
    nifty, vix = (cut(NIFTY, end), cut(VIX, end)) if end else (NIFTY, VIX)
    picks, moods, _ = signals.candidates(data, nifty, vix, {}, CONFIG, DAYS[300])
    days = [d for d in nifty["date"] if d >= DAYS[300]]
    return picks, simulate.run(data, days, picks, moods, CONFIG)


def test_future_data_cannot_change_a_past_signal_or_trade():
    full_picks, full = run()
    end = DAYS[650]
    early_picks, early = run(end)
    assert early_picks, "the test needs some signals"
    assert early_picks == {d: p for d, p in full_picks.items() if d <= end}
    assert early["curve"] == [(d, v) for d, v in full["curve"] if d <= end]
    assert early["trades"] == [t for t in full["trades"] if t["exit_day"] <= end]


def test_day_by_day_indicators_match_the_live_ones():
    b = DATA["S6"]
    s = signals.series(b)
    for i in (250, 600, 899):
        c, h, low = b["close"][: i + 1], b["high"][: i + 1], b["low"][: i + 1]
        assert s["sma_200"][i] == pytest.approx(ind.sma(c, 200))
        assert s["ema_20"][i] == pytest.approx(ind.ema(c, 20))
        assert s["rsi"][i] == pytest.approx(ind.rsi(c))
        assert s["atr"][i] == pytest.approx(ind.atr(h, low, c))
        assert s["macd_histogram"][i] == pytest.approx(ind.macd(c)["histogram"])
        assert s["adx"][i] == pytest.approx(ind.adx(h, low, c)["adx"])


def one_stock(*bars):
    days = DAYS[: len(bars)]
    data = {"A": {"date": days, **{k: [bar[j] for bar in bars] for j, k in enumerate(("open", "high", "low", "close"))},
                  "volume": [1] * len(bars)}}
    picks = {days[0]: [{"symbol": "A", "score": 70, "strength": 90, "atr": 5, "close": 100}]}
    return simulate.run(data, days, picks, {d: "up" for d in days}, CONFIG)


def test_entry_is_the_next_open_and_stop_beats_target():
    trade = one_stock((100, 101, 99, 100), (101, 130, 85, 100))["trades"][0]
    assert trade["entry"] == pytest.approx(101 * 1.001) and trade["why"] == "stop"
    assert trade["exit"] == pytest.approx(90 * 0.999)


def test_gap_through_the_stop_fills_at_the_open():
    trade = one_stock((100, 101, 99, 100), (101, 102, 100, 101), (80, 82, 78, 81))["trades"][0]
    assert trade["why"] == "gap below stop" and trade["exit"] == pytest.approx(80 * 0.999)


def test_position_is_capped_at_ten_percent():
    result = one_stock((100, 101, 99, 100), (100, 101, 99, 100), (100, 125, 99, 120))
    trade = result["trades"][0]
    assert trade["why"] == "target" and trade["qty"] * trade["entry"] <= 50_000


def test_charges_match_the_worked_example():
    assert costs.delivery(119 * 420, "buy", CONFIG["costs"])["total"] == pytest.approx(59.35, abs=0.01)
    assert costs.delivery(119 * 456, "sell", CONFIG["costs"])["total"] == pytest.approx(71.63, abs=0.01)


def test_charges_are_compared_with_kite():
    class Fake:
        def charges(self, orders):
            assert len(orders) == 1
            side = orders[0]["transaction_type"].lower()
            return [{"charges": {"total": costs.delivery(100000, side, CONFIG["costs"])["total"]
                                 - (15.34 if side == "sell" else 0)}}]

    lines, same = charges.compare(Fake(), CONFIG["costs"])
    assert same and len(lines) == 2


def test_backtest_and_live_screen_pick_the_same_stocks():
    picks, _, pools = signals.candidates(DATA, NIFTY, VIX, {}, CONFIG, DAYS[300])
    compared = 0
    for day in list(picks)[::15]:
        store = Store()
        for symbol, b in list(DATA.items()) + [("NIFTY 50", NIFTY), ("INDIA VIX", VIX)]:
            store.put("candles_day", [
                {"symbol": symbol, **{k: b[k][i] for k in b}, "source": "t",
                 "published_at": datetime(d.year, d.month, d.day) + timedelta(hours=19)}
                for i, d in enumerate(b["date"]) if d <= day])
        store.put("pools", [{"pool": "swing", "symbol": s, "rank": i, "median_value": 1.0, "as_of": day}
                            for i, s in enumerate(pools[(day.year, day.month)])])
        morning = datetime.combine(day + timedelta(days=1), time(8, 15), IST)
        market = Market(store, CONFIG, morning)
        live = {s for s in market.pool if s in market.bars and len(market.bars[s]["close"]) > 200
                and not screen.swing_filters(market, s, market.facts(s))[1]}
        assert live == {p["symbol"] for p in picks[day]}, day
        compared += 1
    assert compared >= 3


def test_experiment_choice_ignores_the_judge_years():
    config_ = dict(CONFIG, experiments={"min_trades_to_pick": 1, "variants": {
        "a": {}, "b": {"trailing_stop_atr_multiple": 0}, "c": {"target_r": 0}, "d": {"kinds": ["breakout"]}}})
    picks, moods, _ = signals.candidates(DATA, NIFTY, VIX, {}, CONFIG, DAYS[300])
    choose = [d for d in DAYS[300:600]]
    _, scores = experiments.pick(DATA, choose, picks, moods, config_)
    changed = {s: {k: (v if k == "date" else [x if d <= choose[-1] else x * 3 for x, d in zip(v, b["date"])])
                   for k, v in b.items()} for s, b in DATA.items()}
    assert experiments.pick(changed, choose, picks, moods, config_)[1] == scores


def test_variant_filters_only_narrow_the_picks():
    day = DAYS[0]
    picks = {day: [{"kind": "breakout", "strength": 95, "median_value": 1e9}, {"kind": "pullback", "strength": 75, "median_value": 1e8}]}
    assert len(experiments.keep(picks, {day: "up"}, {})[day]) == 2
    assert len(experiments.keep(picks, {day: "up"}, {"kinds": ["pullback"]})[day]) == 1
    assert len(experiments.keep(picks, {day: "up"}, {"strength_at_least": 90})[day]) == 1
    assert experiments.keep(picks, {day: "sideways"}, {"moods": ["up"]}) == {}
