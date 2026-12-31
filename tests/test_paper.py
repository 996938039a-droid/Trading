"""The fake broker on made-up prices."""

from datetime import date, datetime, timedelta

import pytest

from engine import config
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.paper import broker

CONFIG = config.load()
SIGNAL, D1, D2 = date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1)


def price(store, symbol, day, o, h, low, c):
    store.put("candles_day", [{"symbol": symbol, "date": day, "open": o, "high": h, "low": low, "close": c, "volume": 1,
                               "source": "t", "published_at": utc(datetime.combine(day + timedelta(days=1), datetime.min.time(), IST))}])


def order(store, symbol="A", when=datetime(2026, 12, 31, 8, 30, tzinfo=IST), close=100.0, atr=5.0):
    store.put("paper_orders", [{"desk": "current", "symbol": symbol, "signal_day": SIGNAL, "created_at": utc(when),
                                "close": close, "atr": atr, "score": 70.0, "status": "waiting", "note": "up"}])


def settle(store, days, variant={}):
    broker.settle(store, "current", CONFIG, days, utc(datetime(2027, 1, 5, tzinfo=IST)), variant, lambda line: None)


def test_fill_at_next_open_then_stop_and_ledger_adds_up():
    store = Store()
    price(store, "A", SIGNAL, 100, 101, 99, 100)
    price(store, "A", D1, 101, 102, 100, 101)
    price(store, "A", D2, 95, 96, 80, 85)
    order(store)
    settle(store, [D1])
    held = broker.positions(store, "current")["A"]
    assert held["entry"] == pytest.approx(101.101) and held["qty"] * held["entry"] <= 50_000
    settle(store, [D2])
    assert broker.positions(store, "current") == {}
    why, pnl = store.query("select why, pnl from paper_trades")[0]
    assert why == "stop" or why == "trailing stop"
    cash = broker.account(store, "current", CONFIG)["cash"]
    assert cash == pytest.approx(500_000 + pnl)


@pytest.mark.parametrize("when,low_open,note", [
    (datetime(2026, 12, 31, 9, 30, tzinfo=IST), 101, "after that day's open"),
    (datetime(2026, 12, 31, 8, 30, tzinfo=IST), 80, "below the stop"),
])
def test_late_or_broken_orders_never_fill(when, low_open, note):
    store = Store()
    price(store, "A", D1, low_open, 102, 70, 100)
    order(store, when=when)
    settle(store, [D1])
    status, why = store.query("select status, note from paper_orders")[0]
    assert status == "cancelled" and note in why and broker.account(store, "current", CONFIG)["cash"] == 500_000


def test_sector_limit_and_halt():
    store = Store()
    store.put("sectors", [{"symbol": s, "sector": "Health", "source": "t", "published_at": utc(datetime(2026, 1, 1, tzinfo=IST))}
                          for s in "ABCDEF"])
    for s in "ABCDEF":
        price(store, s, D1, 100, 101, 99, 100)
        order(store, s, atr=1.0)
    settle(store, [D1])
    assert len(broker.positions(store, "current")) == 2  # 25% of the account, 10% each
    store.put("paper_accounts", [{"desk": "current", **broker.account(store, "current", CONFIG), "peak": 600_000.0}])
    settle(store, [D2])
    assert broker.account(store, "current", CONFIG)["halted_on"] == D2


def test_a_split_moves_the_holding_with_the_prices():
    store = Store()
    price(store, "A", SIGNAL, 100, 101, 99, 100)
    price(store, "A", D1, 100, 101, 99, 100)
    order(store)
    settle(store, [D1])
    before = broker.positions(store, "current")["A"]
    price(store, "A", SIGNAL, 50, 50.5, 49.5, 50)
    price(store, "A", D1, 50, 50.5, 49.5, 50)
    price(store, "A", D2, 50, 50.5, 49.5, 50)
    settle(store, [D2])
    after = broker.positions(store, "current")["A"]
    assert after["qty"] == before["qty"] * 2 and after["stop"] < 50


def test_first_run_writes_orders_once_and_takes_no_history():
    from test_screens import NOW, prices

    store = Store()
    prices(store, "NIFTY 50", 0.5, volume=0)
    prices(store, "INDIA VIX", 0.0, start=15)
    prices(store, "UP", 3.0, last_volume=5_000_000)
    prices(store, "FLAT", 0.0)
    prices(store, "DOWN", -1.0)
    store.put("pools", [{"pool": "swing", "symbol": s, "rank": i, "median_value": 1e9, "as_of": NOW.date()}
                        for i, s in enumerate(("UP", "FLAT", "DOWN"))])
    loaded = dict(CONFIG, rules=dict(CONFIG["rules"], signals=dict(CONFIG["rules"]["signals"],
                  max_missing_weight_pct=100, min_total_score=0)))
    for _ in range(2):
        lines = broker.run(store, loaded, NOW, say=lambda line: None)
    assert store.query("select count(*) from paper_orders where desk = 'current'") == [(1,)]
    assert store.query("select count(*) from paper_trades") == [(0,)]
    assert any(line.startswith("current") for line in lines)

    # the same stock signalling again while its buy still waits does not add a second buy
    store.db.execute("update paper_orders set signal_day = signal_day - 1, created_at = created_at - interval 1 day")
    store.db.execute("update paper_levels set signal_day = signal_day - 1, entry = 1e9")
    broker.run(store, loaded, NOW, say=lambda line: None)
    assert store.query("select symbol, status from paper_orders where desk = 'current'") == [("UP", "waiting")]


def test_a_chart_level_order_waits_for_the_price_to_reach_the_entry():
    for high, expect in ((103.0, "waiting"), (106.0, "filled")):
        store = Store()
        price(store, "A", D1, 100, 101, 99, 100)
        price(store, "A", D2, 102, high, 101, 102)
        store.put("paper_orders", [{"desk": "current", "symbol": "A", "signal_day": D1, "created_at": utc(datetime(2026, 1, 1, tzinfo=IST)),
                                    "close": 100.0, "atr": 2.0, "score": 80.0, "status": "waiting", "note": "up"}])
        store.put("paper_levels", [{"desk": "current", "symbol": "A", "signal_day": D1, "entry": 105.0, "stop": 99.0, "target": 120.0}])
        broker.settle(store, "current", CONFIG, [D2], utc(datetime(2030, 1, 1, tzinfo=IST)), CONFIG["paper"]["desks"]["current"], lambda s: None)
        assert store.query("select status from paper_orders") == [(expect,)]
        if expect == "filled":
            assert broker.positions(store, "current")["A"]["entry"] == pytest.approx(105.0 * 1.001, rel=0.001)
