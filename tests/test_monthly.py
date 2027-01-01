"""Momentum with fake money, on made-up prices."""

from datetime import date, timedelta

from engine import config
from engine.ingest.store import Store
from engine.paper import broker
from engine.strategies import monthly
from engine.strategies.daily import Market

from test_manual import at
from test_paper import price

CONFIG = config.load()


def test_late_orders_wait_for_the_next_open_and_the_ledger_adds_up():
    store = Store()
    days = [d for d in (date(2025, 10, 1) + timedelta(n) for n in range(500)) if d.weekday() < 5 and d <= date(2027, 1, 5)]
    data = {s: {f: [] for f in ("date", "open", "high", "low", "close", "volume")} for s in ("NIFTY 50", "UP", "SLOW")}
    for n, day in enumerate(days):
        for symbol, rate in (("NIFTY 50", 1.001), ("UP", 1.003), ("SLOW", 1.001)):
            close = 100 * rate ** n * (1.002 if n % 2 else 1)
            price(store, symbol, day, close, close * 1.01, close * 0.99, close)
            for f, value in zip(data[symbol], (day, close, close * 1.01, close * 0.99, close, 10**7)):
                data[symbol][f].append(value)
    benchmark = data.pop("NIFTY 50")
    first = days.index(date(2027, 1, 1))
    run = lambda upto, when: monthly.run(store, CONFIG, when, Market(data, benchmark, CONFIG, days[:upto][-30:]),
                                         days[:upto], True, say=lambda line: None)
    run(first, at(date(2027, 1, 1), 13))                      # written after that day's open
    assert {r[0] for r in store.query("select symbol from strategy_orders where desk = 'momentum'")} == {"UP", "SLOW"}
    run(first + 1, at(date(2027, 1, 4), 8))
    assert broker.positions(store, "momentum") == {}          # 1 Jan's open had passed
    run(first + 2, at(date(2027, 1, 5), 8))
    held = broker.positions(store, "momentum")
    assert set(held) == {"UP", "SLOW"} and held["UP"]["day"] == date(2027, 1, 4) and broker.reconcile(store, CONFIG) == []
    run(first + 2, at(date(2027, 1, 5), 9))
    assert store.query("select count(*) from strategy_orders where desk = 'momentum'") == [(2,)]      # once a month
