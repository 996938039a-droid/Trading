"""The intraday desk on a made-up day."""

from datetime import date, datetime, timedelta

import pytest

from engine import config, control
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.intraday import desk, runner

CONFIG = config.load()
DAY = date(2026, 12, 30)


def at(hour, minute, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)


def session(after_range=lambda i: (102.5, 103.0, 102.2, 102.8), minutes=375, gap_open=102.0, volume=1000):
    """15 minutes inside 101-102.6, then whatever `after_range` gives for each later minute."""
    bars = []
    for i in range(minutes):
        o, h, low, c = (gap_open, 102.6, 101.0, 102.0) if i < 15 else after_range(i - 15)
        bars.append({"ts": at(9, 15) + timedelta(minutes=i), "open": o, "high": h, "low": low, "close": c, "volume": volume})
    return bars


BEFORE = {"X": {"close": 100.0, "volume": 15_000}}


def run(bars, **kwargs):
    return desk.run_day({"X": bars}, BEFORE, CONFIG, 500_000, "up", **kwargs)


def test_breakout_fills_on_the_next_bar_and_takes_the_target():
    result = run(session(lambda i: (102.5, 103.0, 102.2, 102.8) if i < 30 else (103.0, 108.0, 102.9, 107.0)))
    [trade] = result["trades"]
    assert trade["entry_at"] == at(9, 31)                       # signal on the 09:30 bar, filled next open
    assert trade["entry"] == pytest.approx(102.5 * 1.001)
    assert trade["why"] == "target" and trade["pnl"] > 0
    assert trade["target"] == pytest.approx(trade["entry"] + 1.5 * (trade["entry"] - 101.0))
    assert trade["qty"] * trade["entry"] <= 500_000 * 0.10
    assert trade["qty"] * (trade["entry"] - trade["stop"]) <= 500_000 * 0.0025


def test_forced_exit_and_no_late_entries():
    [trade] = run(session())["trades"]
    assert trade["why"] == "forced exit" and trade["exit_at"] == at(15, 10)
    late = session(lambda i: (101.5, 102.0, 101.2, 101.5) if i < 300 else (102.7, 103.0, 102.5, 102.8))
    assert run(late)["trades"] == []                            # first breakout is after 14:30


def test_no_gap_and_no_volume_means_no_candidate():
    assert run(session(gap_open=100.2))["candidates"] == {}
    assert run(session(gap_open=100.2, volume=3000))["candidates"]   # three times the usual volume


def test_nothing_is_taken_in_hindsight_and_future_bars_change_nothing():
    bars = session()
    assert run(bars, watched=lambda moment: False)["trades"] == []
    assert run(bars, watched=lambda moment: moment >= at(11, 0))["trades"] == []   # it broke out before we looked
    live = run(bars, now=at(9, 32))
    assert live["open"]["X"]["entry_at"] == at(9, 31) and live["trades"] == []
    assert run(bars[:17], now=at(9, 32))["open"] == live["open"]


def test_three_losses_in_a_row_stop_the_desk():
    def bars(start):
        def shape(i):
            if i < start:
                return (101.5, 102.0, 101.2, 101.5)
            return (102.7, 103.0, 102.6, 102.8) if i < start + 2 else (101.0, 101.2, 100.0, 100.5)
        return session(shape)

    data = {s: bars(n) for s, n in zip("ABCDE", (0, 10, 20, 30, 40))}
    result = desk.run_day(data, {s: BEFORE["X"] for s in data}, CONFIG, 500_000, "up")
    assert [t["why"] for t in result["trades"]] == ["stop"] * 3 and "losses" in result["halted"]
    assert desk.run_day(data, {s: BEFORE["X"] for s in data}, CONFIG, 500_000, "panic")["trades"] == []


def stored(store, symbol, bars):
    store.put("candles_minute", [{"symbol": symbol, **b, "ts": utc(b["ts"]), "source": "t",
                                  "published_at": utc(b["ts"] + timedelta(minutes=1))} for b in bars])


def market(store):
    days = [DAY - timedelta(days=n) for n in range(20, 0, -1)]
    for d in days:
        flat = session(gap_open=100, minutes=15, volume=500)
        stored(store, "X", [{**b, "ts": b["ts"].replace(year=d.year, month=d.month, day=d.day)} for b in flat])
        store.put("candles_day", [{"symbol": "X", "date": d, "open": 100, "high": 101, "low": 99, "close": 100,
                                   "volume": 1, "source": "t", "published_at": utc(at(1, 0, d + timedelta(days=1)))}])
    stored(store, "X", session())
    store.put("pools", [{"pool": "intraday", "symbol": "X", "rank": 1, "median_value": 1.0, "as_of": DAY}])


def test_replay_reads_stored_minutes_and_matches_the_expected_trade():
    store = Store()
    market(store)
    before = runner.earlier(store, ["X"], DAY, CONFIG)
    assert before == {"X": {"close": 100.0, "high": 101.0, "volume": 7500.0, "peaks": [101.0]}}
    bars = runner.day_bars(store, ["X"], DAY)["X"]
    assert bars[0]["ts"] == at(9, 15) and len(bars) == 375
    [trade] = desk.run_day({"X": bars}, before, CONFIG, 500_000, "up")["trades"]
    assert trade["entry_at"] == at(9, 31) and trade["why"] == "forced exit"
    lines = runner.replay(store, CONFIG, DAY, DAY, at(18, 0), say=lambda s: None)
    assert lines[0].startswith("Intraday replay")


def test_live_watching_takes_only_what_it_saw(monkeypatch):
    store = Store()
    market(store)
    day = session()
    moments = iter([at(9, 30)] + [at(9, 30) + timedelta(minutes=n) for n in range(0, 400)])
    now = [at(9, 30)]

    def clock():
        return now[0]

    class Client:
        def candles(self, token, interval, start, end):
            rows = [[b["ts"].isoformat(), b["open"], b["high"], b["low"], b["close"], b["volume"]]
                    for b in day if b["ts"] + timedelta(minutes=1) <= now[0]]
            return {"data": {"candles": rows}}

    def sleep(seconds):
        now[0] += timedelta(seconds=max(seconds, 60))

    monkeypatch.setattr(runner.instruments, "all_nse", lambda client: {"X": {"instrument_token": 1}})
    monkeypatch.setattr(runner.regime_history, "build", lambda *a: {DAY: "up"})
    assert runner.live(store, Client(), CONFIG, clock_now=clock, sleep=sleep, say=lambda s: None) == 0
    [(symbol, why, entry_at)] = store.query("select symbol, why, entry_at from intraday_trades")
    assert (symbol, why) == ("X", "forced exit") and entry_at == utc(at(9, 31))

    store.query("delete from intraday_trades")
    store.query("delete from intraday_watch")
    control.set_paused(True)
    now[0] = at(9, 30)
    runner.live(store, Client(), CONFIG, clock_now=clock, sleep=sleep, say=lambda s: None)
    assert store.query("select count(*) from intraday_trades") == [(0,)]


def test_ideas_give_levels_from_the_opening_range():
    bars = {"X": session()}
    result = desk.run_day(bars, BEFORE, CONFIG, 500_000, "up", now=at(9, 40))
    [idea] = runner.ideas(CONFIG, bars, result, at(9, 40), {})["ideas"]
    assert idea["buy_above"] == pytest.approx(102.6 * 1.001) and idea["stop"] == 101.0 and idea["pattern"] == "first 15 minutes' high"
    assert idea["state"] == "above the range"


def test_chart_levels_use_the_swing_low_and_the_next_peak():
    from engine.intraday.desk import chart

    lows = [101, 100, 99.5, 100.5, 101, 101.5]                       # 5-minute lows with one swing low at 99.5
    past = [{"low": low, "high": low + 0.5, "close": low + 0.4} for low in lows for _ in range(5)]
    found = {"high": 102.0, "low": 98.0}
    entry, stop, target, pattern = chart(past, found, {"high": 102.5, "peaks": [103.0, 109.0, 120.0]}, CONFIG)
    assert entry == pytest.approx(102.5 * 1.001) and pattern == "yesterday's high"
    assert 99.3 < stop < 99.5 and target == 109.0                     # 103 does not pay 1.5 times the risk
    assert chart([], found, {}, CONFIG)[1] == 98.0                    # no swing low yet: the range's low
    # two equal lows around a peak of 104: the buy is above that neckline
    shape = [101, 100, 99.0, 100.5, 103.5, 102, 100, 99.1, 100, 101]
    past = [{"low": low, "high": low + 0.5, "close": low + 0.4} for low in shape for _ in range(5)]
    entry, _, _, pattern = chart(past, found, {}, CONFIG)
    assert entry == pytest.approx(104.0 * 1.001) and pattern == "double-bottom neckline"
