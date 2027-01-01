"""The trade log, on made-up trades."""

from datetime import date, datetime, timedelta

from engine import config, learn
from engine.ingest.candles import IST
from engine.ingest.store import Store

from test_paper import price

CONFIG = config.load()


def test_a_trade_is_logged_once_with_only_earlier_prices_then_finished_and_a_skip_followed():
    store = Store()
    first = date(2026, 9, 1)
    days = [first + timedelta(n) for n in range(100)]
    for n, day in enumerate(days):
        price(store, "A", day, 100 + n, 102 + n, 99 + n, 100 + n)
        price(store, "NIFTY 50", day, 100, 101, 99, 100)
    buy, sell = days[60], days[65]
    store.put("paper_fills", [{"desk": "mine", "symbol": "A", "date": buy, "side": "buy", "qty": 10, "price": 160.0, "charges": 5.0},
                              {"desk": "mine", "symbol": "A", "date": sell, "side": "sell", "qty": 10, "price": 165.0, "charges": 6.0}])
    store.put("paper_trades", [{"desk": "mine", "symbol": "A", "entry_day": buy, "exit_day": sell, "qty": 10, "entry": 160.0,
                                "exit": 165.0, "why": "you sold", "pnl": 39.0}])
    store.put("strategy_orders", [{"desk": "flag", "symbol": "A", "signal_day": days[30], "side": "buy", "stop": 50.0,
                                   "target": 140.0, "status": "cancelled", "note": "no free slot"}])
    now = datetime.combine(days[-1] + timedelta(1), datetime.min.time(), IST)
    assert learn.update(store, CONFIG, now, say=lambda s: None) == 3
    assert learn.update(store, CONFIG, now, say=lambda s: None) == 0
    rows = {r["kind"]: r for r in learn.entries(store)}
    assert rows["trade"]["at_buy"]["values"]["close"] == 159          # the day before the buy
    assert rows["trade"]["who"] == "you" and rows["trade"]["after"]["charges"] == 11.0
    assert rows["skipped"]["after"] == {"sessions": 20, "pct": rows["skipped"]["after"]["pct"], "reached": "target"}
    card = learn.scorecard(store, CONFIG)
    assert card["closed"] == 1 and not card["enough"] and card["ideas"] == []


def test_an_idea_needs_enough_trades_on_both_sides():
    group = {"enough": False, "with": {"avg_pct": -5.0}, "without": {"avg_pct": 1.0}}
    assert learn.weak([group], CONFIG) == []
    assert learn.weak([group | {"enough": True}], CONFIG)
