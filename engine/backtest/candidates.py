"""Candidate strategies, tested the same way as the ones on the dashboard. A study only.

Nothing here trades or appears in the app. The settings are the ones common in published work and
were written down before any result was seen. Each is judged by the same pass mark as the others
(engine/strategies/daily.judge): both periods, against Nifty and against an equal share of the pool.

Run on a copy of the database: uv run python -m engine.backtest.candidates copy.duckdb report.txt
"""

import sys
from datetime import date, datetime
from math import floor
from pathlib import Path

from engine import config as settings
from engine.backtest import report
from engine.backtest.costs import delivery
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily

YEAR, MONTH = 252, 21
MONTHLY = {   # how many are held, and how far down the list a holding may slip before it is sold
    "momentum": dict(name="Momentum: strongest over 12 months, checked monthly", hold=15, keep=30, filtered=False),
    "momentum_filtered": dict(name="Momentum, in cash while Nifty is below its 200-day average", hold=15, keep=30, filtered=True),
    "low_vol": dict(name="Steadiest stocks (lowest daily swings), checked monthly", hold=20, keep=40, filtered=False),
    "near_high": dict(name="Closest to their 1-year high, checked monthly", hold=15, keep=30, filtered=False),
}
DIP = dict(name="Short dip in an uptrend (2-day RSI)", max_open_positions=8, rsi_below=10, out_above_average=5,
           max_stop_pct=8, max_sessions=10)


def score(kind: str, close: list, i: int) -> float | None:
    """Higher is better. Uses candles up to i only."""
    if i < YEAR:
        return None
    year = close[i - YEAR:i + 1]
    if kind == "near_high":
        return close[i] / max(year)
    moves = [b / a - 1 for a, b in zip(year, year[1:])]
    mean = sum(moves) / len(moves)
    vol = (sum((m - mean) ** 2 for m in moves) / len(moves)) ** 0.5
    if not vol:
        return None
    if kind == "low_vol":
        return -vol
    return (close[i - MONTH] / close[i - YEAR] - 1) / vol      # momentum skips the latest month


def ranked(kind: str, market, day) -> list[str]:
    found = []
    for symbol in market.strength(day):            # the month's liquid stocks
        s = market.stocks[symbol]
        value = score(kind, s.close, s.index[day])
        if value is not None:
            found.append((value, symbol))
    return [symbol for _, symbol in sorted(found, reverse=True)]


def rotate(kind: str, rules: dict, market, days: list, config: dict) -> dict:
    """On the first session of a month, trade to the list made from the previous session's closes."""
    costs, slip = config["costs"], config["backtest"]["slippage_pct"] / 100
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    cash, held, trades, curve, charges, previous = float(start), {}, [], [], 0.0, None

    def sell(symbol, price, day, why):
        nonlocal cash, charges
        p = held.pop(symbol)
        price *= 1 - slip
        fee = delivery(p["qty"] * price, "sell", costs)["total"]
        cash += p["qty"] * price - fee
        charges += fee
        trades.append({"symbol": symbol, "entry_day": p["day"], "exit_day": day, "qty": p["qty"], "entry": p["entry"],
                       "exit": price, "why": why, "pnl": p["qty"] * (price - p["entry"]) - fee - p["charges"]})

    for day in days:
        for symbol in list(held):          # a stock that stopped trading is written off at its last price
            s = market.stocks[symbol]
            if day not in s.index and (day - max(d for d in s.date if d < day)).days > 30:
                sell(symbol, held[symbol]["last"] / (1 - slip), day, "stopped trading")
        if previous and previous.month != day.month:
            order = ranked(kind, market, previous)
            if rules["filtered"] and not market.open_for_buys(previous):
                order = []
            place = {symbol: n for n, symbol in enumerate(order)}
            for symbol in list(held):
                i = market.stocks[symbol].index.get(day)
                if i is not None and place.get(symbol, 10**9) >= rules["keep"]:
                    sell(symbol, market.stocks[symbol].open[i], day, "fell down the list")
            equity = cash + sum(p["qty"] * p["last"] for p in held.values())
            for symbol in order[:rules["keep"]]:
                if len(held) >= rules["hold"]:
                    break
                i = market.stocks[symbol].index.get(day)
                if symbol in held or i is None:
                    continue
                entry = market.stocks[symbol].open[i] * (1 + slip)
                qty = floor(min(equity / rules["hold"], cash * 0.995) / entry)
                if qty <= 0:
                    continue
                fee = delivery(qty * entry, "buy", costs)["total"]
                cash -= qty * entry + fee
                charges += fee
                held[symbol] = {"day": day, "qty": qty, "entry": entry, "charges": fee, "last": entry}
        for symbol, p in held.items():
            i = market.stocks[symbol].index.get(day)
            if i is not None:
                p["last"] = market.stocks[symbol].close[i]
        curve.append((day, cash + sum(p["qty"] * p["last"] for p in held.values())))
        previous = day
    return {"trades": trades, "curve": curve, "start": start, "charges": charges}


def dips(rules: dict, market, days: list, config: dict) -> dict:
    common = config["strategies"]["common"]
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    cash, held, orders, trades, curve, charges = float(start), {}, [], [], [], 0.0
    rsi, short = {}, {}
    for symbol, s in market.stocks.items():
        rsi[symbol] = ind.padded(ind.rsi_all(s.close, 2), len(s.close))
        short[symbol] = ind.sma_all(s.close, rules["out_above_average"])
    for day in days:
        def bar(symbol):
            s = market.stocks[symbol]
            i = s.index.get(day)
            return None if i is None else (s.open[i], s.high[i], s.low[i], s.close[i])

        cash, fills, done, _ = daily.advance(cash, held, orders, day, bar, rules, common, config)
        trades += done
        charges += sum(f["charges"] for f in fills)
        curve.append((day, cash + sum(p["qty"] * p["last"] for p in held.values())))
        orders, wanted = [], []
        for symbol in held:
            i = market.stocks[symbol].index.get(day)
            if i is not None and short[symbol][i] and market.stocks[symbol].close[i] > short[symbol][i]:
                orders.append({"symbol": symbol, "side": "sell", "why": "bounced"})
        if market.open_for_buys(day):
            for symbol, strength in market.strength(day).items():
                s = market.stocks[symbol]
                i = s.index[day]
                if symbol not in held and i >= 200 and s.close[i] > s.sma200[i] and rsi[symbol][i] is not None \
                        and rsi[symbol][i] < rules["rsi_below"]:
                    wanted.append((rsi[symbol][i], symbol, s.close[i], strength))
        orders += [{"symbol": symbol, "side": "buy", "close": close, "stop": close * (1 - rules["max_stop_pct"] / 100),
                    "target": None, "score": strength} for _, symbol, close, strength in sorted(wanted)]
    return {"trades": trades, "curve": curve, "start": start, "charges": charges}


def run(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    say("Loading prices")
    data, benchmark, _, _ = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["strategies"]["test"]["halves"][0][0])
    days = [d for d in benchmark["date"] if d >= first]
    market = daily.Market(data, benchmark, config, days)
    pool = daily.pool_curve(market, days)
    lines = [f"Candidate strategies, {days[0]} to {days[-1]}, after charges and slippage. "
             "Only stocks with stored prices are tested, which flatters all of them; compare with the pool."]
    todo = [(rules["name"], lambda k=kind, r=rules: rotate(k.replace("_filtered", ""), r, market, days, config))
            for kind, rules in MONTHLY.items()] + [(DIP["name"], lambda: dips(DIP, market, days, config))]
    for name, work in todo:
        say(f"Testing {name}")
        verdict = daily.judge(work(), pool, benchmark, config)
        lines.append(f"{name}\n    {daily.describe(verdict)} Charges Rs {verdict['charges']:,.0f}.")
        say("  " + lines[-1])
    return lines


def main(database: str, out: str) -> None:
    lines = run(Store(database), settings.load(), datetime.now(IST), say=lambda t: print(t, flush=True))
    Path(out).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
