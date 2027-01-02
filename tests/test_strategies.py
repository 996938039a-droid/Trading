"""Chart patterns and their fake accounts, on made-up candles."""

import pytest
from datetime import date, datetime, timedelta

from engine import config
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.intraday import desk
from engine.paper import broker
from engine.publish import documents
from engine.strategies import board, daily, patterns

CONFIG = config.load()
RULES = CONFIG["strategies"]["daily"]


def days(n, first=date(2024, 1, 1)):
    out, d = [], first
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bars(rows, first=date(2024, 1, 1)):
    """rows of (open, high, low, close, volume)."""
    return {"date": days(len(rows), first), **{k: [r[i] for r in rows] for i, k in
            enumerate(("open", "high", "low", "close", "volume"))}}


def flag_rows():
    rows = [(p, p + 1, p - 1, p, 1000) for p in (100 + 0.2 * i for i in range(280))]
    base = rows[-1][3]
    rows += [(base + 3 * i, base + 3 * i + 4, base + 3 * i - 1, base + 3 * i + 3, 3000) for i in range(1, 11)]
    top = rows[-1][3]
    rows += [(top - 3 * i + 3, top - 3 * i + 3.5, top - 3 * i - 1, top - 3 * i, 500) for i in range(1, 6)]
    low = rows[-1][3]
    return rows + [(low - 0.5, low + 5, low - 1, low + 4.5, 800)]


def test_flag_is_found_only_with_the_turning_candle_and_sees_no_future():
    s = patterns.Stock(bars(flag_rows()))
    i = len(s.close) - 1
    found = patterns.flag(s, i, RULES["flag"], 80)
    assert found and found["stop"] < s.close[i] < found["target"]
    assert patterns.flag(s, i - 1, RULES["flag"], 80) is None
    more = patterns.Stock(bars(flag_rows() + [(1, 500, 1, 400, 99999)] * 3))
    assert patterns.flag(more, i, RULES["flag"], 80) == found


def test_double_bottom_needs_the_first_close_above_the_neckline():
    prices = [100 + 0.3 * i for i in range(230)]
    top = prices[-1]
    prices += [top - 3 * i for i in range(1, 11)] + [top - 30 + 3 * i for i in range(1, 9)]
    prices += [top - 6 - 3 * i for i in range(1, 9)] + [top - 30 + 3 * i for i in range(1, 9)] + [top - 4]
    rows = [(p, p + 0.5, p - 0.5, p, 1000) for p in prices]
    rows[-1] = rows[-1][:4] + (4000,)
    s = patterns.Stock(bars(rows))
    found = patterns.double_bottom(s, len(rows) - 1, RULES["double_bottom"], 80)
    assert found and found["target"] > s.close[-1] > found["stop"]
    assert patterns.double_bottom(s, len(rows) - 2, RULES["double_bottom"], 80) is None


def test_stage_two_uses_only_the_finished_week():
    rows = [(100, 102, 98, 100 + (i % 3) * 0.2, 1000) for i in range(200)]
    rows += [(101, 112, 101, 111, 9000)] * 5 + [(111, 112, 110, 111, 1000)]
    s = patterns.Stock(bars(rows))
    hits = [i for i in range(190, len(rows)) if patterns.stage2(s, i, RULES["stage2"], 80)]
    assert len(hits) == 1
    i = hits[0]
    assert s.date[i].weekday() == 0 and patterns.stage2(patterns.Stock(bars(rows[:i + 1])), i, RULES["stage2"], 80)


def test_a_strategy_account_fills_next_open_and_the_ledger_adds_up():
    common = CONFIG["strategies"]["common"]
    order = {"symbol": "A", "side": "buy", "close": 100.0, "stop": 95.0, "target": 110.0}
    held = {}
    cash, fills, trades, outcomes = daily.advance(500_000, held, [order], date(2026, 12, 31), lambda s: (101, 102, 100, 101),
                                                  RULES["flag"], common, CONFIG)
    assert outcomes["A"][0] == "filled" and held["A"]["qty"] * held["A"]["entry"] <= 50_000
    cash, more, trades, _ = daily.advance(cash, held, [], date(2027, 1, 1), lambda s: (108, 111, 107, 110),
                                          RULES["flag"], common, CONFIG)
    assert not held and trades[0]["why"] == "target"
    flow = sum((-1 if f["side"] == "buy" else 1) * f["qty"] * f["price"] - f["charges"] for f in fills + more)
    assert abs(cash - 500_000 - flow) < 0.01
    far = daily.advance(500_000, {}, [order], date(2026, 12, 31), lambda s: (105, 106, 104, 105), RULES["flag"], common, CONFIG)
    assert far[3]["A"][0] == "cancelled"


def store_with(rows_by_symbol, first):
    store = Store()
    for symbol, rows in rows_by_symbol.items():
        b = bars(rows, first)
        store.put("candles_day", [{"symbol": symbol, "date": d, "open": b["open"][i], "high": b["high"][i],
                                   "low": b["low"][i], "close": b["close"][i], "volume": b["volume"][i] * 100_000,
                                   "source": "t", "published_at": utc(datetime.combine(d + timedelta(days=1), datetime.min.time(), IST))}
                                  for i, d in enumerate(b["date"])])
    return store


def test_forward_run_writes_an_order_then_fills_it():
    rows = flag_rows()
    last = rows[-1][3]
    nifty = [(100 + i, 101 + i, 99 + i, 100 + i, 1) for i in range(len(rows) + 1)]
    store = store_with({"NIFTY 50": nifty, "A": rows + [(last, last + 1, last - 1, last, 800)],
                        "B": [(50, 51, 49, 50, 1000)] * (len(rows) + 1)}, date(2024, 1, 1))
    calendar = days(len(rows) + 1)
    signal, after = calendar[len(rows) - 1], calendar[len(rows)]
    morning = lambda d: datetime.combine(d, datetime.min.time(), IST).replace(hour=8) + timedelta(days=1)
    quiet = lambda line: None
    daily.run(store, CONFIG, morning(signal), say=quiet)
    assert store.query("select side, status from strategy_orders where desk = 'flag' and symbol = 'A'") == [("buy", "waiting")]
    daily.run(store, CONFIG, morning(after), say=quiet)
    assert broker.positions(store, "flag")["A"]["day"] == after and broker.reconcile(store, CONFIG) == []
    daily.run(store, CONFIG, morning(after), say=quiet)
    assert broker.reconcile(store, CONFIG) == []


def test_luck_and_board():
    assert daily.luck([0.02] * 60, 6, 200) == 0 and daily.luck([-0.01] * 60, 6, 200) == 1
    store = Store()
    book = {"desks": [{"desk": d, "value": 500_000.0, "curve": [], "holdings": []} for d in broker.accounts(CONFIG)]}
    rows = board.build(store, CONFIG, book, __import__("pathlib").Path("/nonexistent"))["rows"]
    assert len(rows) == 17 and {r["term"] for r in rows} == {"intraday", "swing", "long", "yours"}


def test_intraday_triggers():
    day = datetime(2026, 12, 30, 10, 0, tzinfo=IST)
    past = [{"ts": day, "open": 100, "high": 101, "low": 100.0, "close": 100.5, "volume": 100}] * 40
    found = {"high": 200, "low": 1}
    bar = {"ts": day, "open": 100.6, "high": 102, "low": 100.6, "close": 101.8, "volume": 500}
    assert desk.trigger("prior_high", bar, past, 100.6, 1.0, found, {"high": 101.2}, CONFIG) == 100.0
    assert desk.trigger("vwap", bar, past, 100.1, 0.9, found, {}, CONFIG) == 100.0
    assert desk.trigger("vwap", bar, past, 100.1, 0.5, found, {}, CONFIG) is None


def test_joined_share_histories_are_cut_but_crashes_are_kept():
    data = {"A": {"close": [0.1, 0.2, 500.0, 510.0], "volume": [1, 2, 3, 4]}, "B": {"close": [100.0, 30.0, 45.0], "volume": [1, 2, 3]}}
    out = daily.unbroken(data, 100)
    assert out["A#1"] == {"close": [0.1, 0.2], "volume": [1, 2]} and out["A"] == {"close": [500.0, 510.0], "volume": [3, 4]}
    assert out["B"] == data["B"] and set(out) == {"A", "A#1", "B"}


def test_chart_levels_come_from_peaks_and_lows_and_see_no_future():
    from engine.strategies import levels

    closes = [100 + (i % 40 if i % 40 < 20 else 40 - i % 40) for i in range(300)] + [112]
    high, low = [c + 1 for c in closes], [c - 1 for c in closes]
    found = levels.levels(high, low, closes, 300, 2.0, CONFIG["strategies"]["levels"])
    assert found["stop"] < closes[300] < found["entry"] < found["target"]
    assert found["entry"] == pytest.approx(121 * 1.005)            # just through the earlier peak (high 121)
    assert levels.levels(high + [999] * 9, low + [1] * 9, closes + [500] * 9, 300, 2.0, CONFIG["strategies"]["levels"]) == found
    days_ = days(301)
    data = {"A": {"date": days_, "open": closes, "high": high, "low": low, "close": closes}}
    result = levels.backtest(data, days_[-60:], {days_[-59]: [{"symbol": "A", "score": 80, "atr": 2.0}]}, {}, CONFIG)
    assert result["curve"] and result["start"] == 500_000


def test_chart_level_trades_can_be_measured():
    from engine.backtest import simulate
    from engine.strategies import levels

    closes = [100 + (i % 40 if i % 40 < 20 else 40 - i % 40) for i in range(300)] + [112 + 2 * i for i in range(30)]
    high, low, days_ = [c + 1 for c in closes], [c - 1 for c in closes], days(330)
    data = {"A": {"date": days_, "open": closes, "high": high, "low": low, "close": closes}}
    result = levels.backtest(data, days_[-30:], {days_[300]: [{"symbol": "A", "score": 80, "atr": 2.0}]}, {}, CONFIG)
    assert len(result["trades"]) == 1 and result["trades"][0]["risk"] > 0
    assert simulate.measure(result)["trades"] == 1


def test_shapes_are_found_only_while_unbroken():
    from engine.strategies import shapes

    rules = CONFIG["strategies"]["levels"]["shapes"]

    def candles(points, step=5):
        closes = [a + (b - a) * k / step for a, b in zip(points, points[1:]) for k in range(step)] + [points[-1]]
        return [c + 0.5 for c in closes], [c - 0.5 for c in closes], closes

    def names(points):
        high, low, close = candles(points)
        return {f["name"]: f for f in shapes.find(high, low, close, 1.0, 2, rules)}

    double = names([110, 100, 108, 100.2, 105])["double bottom"]
    assert double["level"] == 108.5 and double["under"] == 99.5
    assert "inverse head and shoulders" in names([110, 102, 108, 96, 108, 102.3, 106])
    assert "ascending triangle" in names([100, 110, 102, 110.2, 105, 108])
    assert "bull flag" in names([100, 100, 112, 108, 109])
    assert "double bottom" not in names([110, 100, 108, 100.2, 112])     # already broken out


def test_patterns_are_read_forming_broken_out_and_upside_down():
    from engine.strategies import shapes

    rules = CONFIG["strategies"]["levels"]["shapes"]

    def read(points):
        closes = [a + (b - a) * k / 5 for a, b in zip(points, points[1:]) for k in range(5)] + [points[-1]]
        found = shapes.read(list(range(len(closes))), [c + 0.5 for c in closes], [c - 0.5 for c in closes], closes, 1.0, 2, rules)
        return {f["name"]: f for f in found}

    forming = read([110, 100, 108, 100.2, 105])["double bottom"]
    assert forming["status"] == "forming" and forming["level"] == 108.5 and forming["target"] == 117.5
    assert read([110, 100, 108, 100.2, 109])["double bottom"]["status"] == "broke out"
    top = read([90, 100, 92, 99.8, 95])["double top"]
    assert top["side"] == "down" and top["level"] == 91.5 and top["target"] < top["level"]
    assert [p[1] for p in top["points"]] == [100.5, 91.5, 100.3]


def test_candle_signals_need_the_right_move_before_them():
    from engine.strategies import candles

    falling = [(110 - 2 * k, 110.5 - 2 * k, 107.5 - 2 * k, 108 - 2 * k) for k in range(8)]
    hammer = falling + [(94.0, 94.6, 90.0, 94.5)]
    found = lambda rows: {s["name"]: s["side"] for s in candles.read(list(range(len(rows))), *map(list, zip(*rows)), 3.0)}
    assert found(hammer)["hammer"] == "up"
    rising = [(100 + 2 * k, 102.5 + 2 * k, 99.5 + 2 * k, 102 + 2 * k) for k in range(8)]
    assert found(rising + [(116.0, 116.6, 112.0, 116.5)])["hanging man"] == "down"
    assert "three white soldiers" in found(rising)
    assert found(falling + [(93.0, 97.0, 92.8, 96.8)]).get("bullish engulfing") == "up"


def test_the_added_patterns_do_not_change_the_entries():
    from engine.strategies import shapes

    rules = CONFIG["strategies"]["levels"]["shapes"]
    closes = [120, 115, 110, 105, 100, 105, 110, 105, 100, 105, 110, 105, 100, 103, 106]
    high, low = [c + 0.5 for c in closes], [c - 0.5 for c in closes]
    assert "triple bottom" in {f["name"] for f in shapes.more(high, low, closes, 1.0, 2, rules)}
    assert "triple bottom" not in {f["name"] for f in shapes.find(high, low, closes, 1.0, 2, rules)}
    assert "triple bottom" in {f["name"] for f in shapes.read(list(range(len(closes))), high, low, closes, 1.0, 2, rules)}
