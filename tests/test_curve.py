"""The speeding-up strategy, on made-up prices."""

from datetime import date, timedelta

from engine import config
from engine.ingest.store import Store
from engine.paper import broker
from engine.strategies import curve
from engine.strategies.daily import Market
from engine.strategies.patterns import Stock

from test_manual import at
from test_paper import price

CONFIG = config.load()
RULES = CONFIG["strategies"]["curve"]["speedup"]
START, RAMP, STEADY, FLAT = 260, 20, 40, 40


def path():
    """Flat, then a rise that speeds up, then a steady rise, then flat again."""
    steps = [0.0] * START + [0.4 * (k + 1) / RAMP for k in range(RAMP)] + [0.4] * STEADY + [0.0] * FLAT
    close, out = 100.0, []
    for step in steps:
        close += step
        out.append(close)
    return out


def sessions(n):
    days, day = [], date(2025, 1, 1)
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def bars(closes, days):
    return {"date": list(days), "open": list(closes), "high": [c + 1 for c in closes], "low": [c - 1 for c in closes],
            "close": list(closes), "volume": [10**7] * len(closes)}


def test_lines_do_not_see_the_future():
    closes, days = path(), sessions(len(path()))
    whole = curve.figures(Stock(bars(closes, days)), RULES)
    cut = curve.figures(Stock(bars(closes[:300], days[:300])), RULES)
    assert all(whole[k][:300] == cut[k] for k in whole)


def test_it_buys_the_speeding_up_sells_half_as_it_fades_and_the_rest_when_flat():
    closes, days = path(), sessions(len(path()))
    data, benchmark = {"UP": bars(closes, days)}, bars([1000 * 1.001 ** n for n in range(len(days))], days)
    market = Market(data, benchmark, CONFIG, days[200:])
    result = curve.backtest(RULES, market, days[200:], {"UP": "Auto"}, CONFIG)
    trade, = result["trades"]
    assert days[START] <= trade["entry_day"] <= days[START + RAMP + 2]
    assert trade["why"] == "the average turned flat" and trade["exit_day"] > days[START + RAMP + STEADY]
    assert trade["pnl"] > 0 and abs(result["curve"][-1][1] - result["start"] - trade["pnl"]) < 0.01
    assert trade["qty"] * trade["entry"] <= 0.1 * result["start"]
    f = curve.figures(market.stocks["UP"], RULES)
    halved = [i for i in range(START, len(days)) if curve.leave(f, i, START, False, RULES) == ("sell_half", "the rise stopped speeding up")]
    assert halved and days[halved[0]] > days[START + RAMP]
    assert curve.leave(f, halved[0], START, True, RULES) is None                         # only half, only once
    assert curve.leave(f, halved[0], START, False, RULES | {"sell_all_on_fade": True})[0] == "sell"


def test_the_account_follows_the_same_rules_and_its_ledger_adds_up():
    closes, days = path(), sessions(len(path()))
    store = Store()
    for n, day in enumerate(days):
        price(store, "UP", day, closes[n], closes[n] + 1, closes[n] - 1, closes[n])
    data, benchmark = {"UP": bars(closes, days)}, bars([1000 * 1.001 ** n for n in range(len(days))], days)
    said = []
    for n in range(START - 5, len(days)):
        seen = days[:n + 1]
        when = at(days[n] + timedelta(days=1), 7)
        market = Market(data, benchmark, CONFIG, seen[-30:])
        curve.run(store, CONFIG, when, market, data, seen, True, say=said.append)
    sides = [r[0] for r in store.query("select side from paper_fills where desk = 'speedup' order by date")]
    assert sides == ["buy", "sell_half", "sell"] and broker.positions(store, "speedup") == {}
    assert broker.reconcile(store, CONFIG) == []
    (pnl,), = store.query("select pnl from paper_trades where desk = 'speedup'")
    assert abs(broker.account(store, "speedup", CONFIG)["cash"] - 500000 - pnl) < 0.01


def test_a_sector_is_never_more_than_a_quarter():
    order = lambda s: {"symbol": s, "side": "buy", "close": 100.0, "stop": 95.0}
    cash, held = 500000.0, {}
    curve.advance(cash, held, [order(s) for s in "ABCD"], date(2026, 1, 2), lambda s: (100, 101, 99, 100),
                  dict.fromkeys("ABCD", "Auto"), RULES, CONFIG)
    assert sum(p["qty"] * p["entry"] for p in held.values()) <= 0.2501 * cash and len(held) == 3


def test_other_lengths_do_not_share_lines():
    closes, days = path(), sessions(len(path()))
    market = Market({"UP": bars(closes, days)}, bars([1000 * 1.001 ** n for n in range(len(days))], days), CONFIG, days[200:])
    short = curve.lines_for(market, "UP", RULES | {"average": 2})
    assert curve.lines_for(market, "UP", RULES)["average"] != short["average"]
