"""Momentum with fake money, on made-up prices."""

from datetime import date, timedelta

import pytest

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


def test_the_model_account_buys_the_models_order_and_survives_a_failure(monkeypatch):
    store = Store()
    days = [d for d in (date(2025, 10, 1) + timedelta(n) for n in range(500)) if d.weekday() < 5 and d <= date(2027, 1, 5)]
    data = {s: {f: [] for f in ("date", "open", "high", "low", "close", "volume")} for s in ("NIFTY 50", "UP", "SLOW")}
    for n, day in enumerate(days):
        for symbol in data:
            price(store, symbol, day, 100, 101, 99, 100)
            for f, value in zip(data[symbol], (day, 100, 101, 99, 100, 10**7)):
                data[symbol][f].append(value)
    benchmark = data.pop("NIFTY 50")
    market, when = Market(data, benchmark, CONFIG, days[-30:]), at(date(2027, 1, 4), 8)
    ordered = lambda desk: [r[0] for r in store.query("select symbol from strategy_orders where desk = ? order by score desc", desk)]
    said = []

    def broken(*args):
        raise MemoryError("out of memory")

    monkeypatch.setattr(monthly.model, "ranking", broken)
    monthly.run(store, CONFIG, when, market, days, True, say=said.append)
    assert ordered("model") == [] and any("no ranking" in line for line in said)
    monkeypatch.setattr(monthly.model, "ranking", lambda *args: ["SLOW", "UP"])
    monthly.run(store, CONFIG, when, market, days, True, say=said.append)
    assert ordered("model") == ["SLOW", "UP"]


def test_the_ranking_sees_nothing_after_the_month_end_and_is_kept(monkeypatch):
    from engine.backtest import ml, ml_full, report
    from engine.strategies import model
    from tests.test_ml import made_up, sessions

    days = sessions(1300)
    month_end = ml.month_ends(days)[-2]
    rules = CONFIG["strategies"]
    cfg = CONFIG | {"strategies": rules | {"test": rules["test"] | {"halves": [[str(days[800]), str(days[1050])], [str(days[1051]), str(days[-1])]]},
                                           "common": rules["common"] | {"min_median_value_traded_rs": 0},
                                           "ml": rules["ml"] | {"every_sessions": 20},
                                           "ml_full": rules["ml_full"] | {"seeds": 1, "check_years": 1, "least_cases_to_choose": 30,
                                                                          "trees": {"max_iter": 5, "max_features": 0.3},
                                                                          "settings": [{"max_depth": 2, "min_samples_leaf": 5}]}}}
    cfg["universe"] = CONFIG["universe"] | {"min_sessions_to_rank": 20}
    data = {f"S{n}": made_up(days, n) for n in range(8)}
    monkeypatch.setattr(report, "load", lambda *a: (data, made_up(days, 98), made_up(days, 99), {"sp500": [(d, 100 + i) for i, d in enumerate(days)]}))
    order = model.ranking(Store(), cfg, at(date(2027, 1, 1), 7), month_end, say=lambda line: None)
    assert sorted(order) == sorted(data)
    upto = days.index(month_end) + 1
    for bars in data.values():                                  # nothing later may matter
        bars["close"][upto:] = [1.0] * (len(days) - upto)
    model.CACHE.unlink()
    assert model.ranking(Store(), cfg, at(date(2027, 1, 1), 7), month_end, say=lambda line: None) == order
    monkeypatch.setattr(report, "load", lambda *a: pytest.fail("kept rankings are reused"))
    assert model.ranking(Store(), cfg, at(date(2027, 1, 1), 7), month_end) == order
