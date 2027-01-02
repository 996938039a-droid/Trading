"""Past test of a reel's two opening-range day-trading rules: the retest, and "enter on the break".

A study only: nothing here is used for trading. The rules, and which of them are ours because the reel states
none, are in docs/DECISIONS.md, written before any result.

Run on a copy of the database: uv run python -m engine.backtest.opening_range copy.duckdb report.txt
"""

import sys
from datetime import date
from pathlib import Path

import numpy as np

from engine import config as settings
from engine.backtest.costs import intraday
from engine.backtest.vwap_ema import OPENS, chance, minutes, summary
from engine.ingest.store import Store

VERSIONS = tuple((f"{title}, {'both ways' if both else 'buying only'}", key, both)
                 for key, title in (("original", "A, wait for the price to come back"), ("improved", "B, enter on the break"))
                 for both in (False, True))


def days_of(rows: list[tuple]) -> list[tuple]:
    """(ts, open, high, low, close) minutes in Indian time, oldest first, to [(day, [(minute, o, h, l, c)])]."""
    out = []
    for ts, o, h, low, c in rows:
        at = ts.hour * 60 + ts.minute
        if not OPENS <= at < OPENS + 375:
            continue
        if not out or out[-1][0] != ts.date():
            out.append((ts.date(), []))
        out[-1][1].append((at, o, h, low, c))
    return out


def one_day(bars: list[tuple], trend: int, how: dict, rules: dict, both: bool) -> tuple | None:
    """(side, entry, leave) for one stock's day, or None. `bars` are that day's minutes.

    `trend` is 1 or -1 from earlier days' closes, 0 when it is not known or not asked for.
    """
    end = OPENS + rules["range_minutes"]
    opening = [b for b in bars if b[0] < end]
    if len(opening) < rules["least_range_candles"]:
        return None
    top, bottom = max(b[2] for b in opening), min(b[3] for b in opening)
    if top <= bottom:
        return None
    size, last, out = rules["minutes"], minutes(rules["last_signal"]), minutes(rules["exit_at"])
    closes = {}                                       # 5-minute candle start: (index of its last minute, close)
    for k, b in enumerate(bars):
        if b[0] >= end:
            closes[OPENS + (b[0] - OPENS) // size * size] = (k, b[4])
    breaks = next(((start, k, 1 if c > top else -1) for start, (k, c) in closes.items()
                   if (c > top or c < bottom) and start + size <= last), None)
    if breaks is None:
        return None
    _, k, side = breaks
    if (side < 0 and not both) or (how["trend_sessions"] and trend != side):
        return None
    if how["enter_on_break"]:
        at, price = k + 1, None
    else:
        level, other = (top, bottom) if side == 1 else (bottom, top)
        finished = {index: c for index, c in closes.values()}
        at = None
        for j in range(k + 1, len(bars)):
            b = bars[j]
            if b[0] > last:
                break
            if (b[3] <= level if side == 1 else b[2] >= level):
                at, price = j, min(b[1], level) if side == 1 else max(b[1], level)
                break
            if j in finished and (finished[j] - other) * side < 0:
                break
        if at is None:
            return None
    if at >= len(bars) or bars[at][0] >= out:
        return None
    entry = bars[at][1] if price is None else price
    risk = how["stop_ranges"] * (top - bottom) if how["stop_ranges"] else side * (entry - (bottom if side == 1 else top))
    if risk <= 0:                                     # it opened beyond the other side
        return None
    stop, target = entry - side * risk, entry + side * how["target_r"] * risk
    for j in range(at, len(bars)):
        minute, o, h, low, c = bars[j]
        if minute >= out:
            return side, entry, o
        if j > at and (o - stop) * side <= 0:
            return side, entry, o
        if (low <= stop if side == 1 else h >= stop):
            return side, entry, stop
        # the entry minute's high may have come before the fill, unless the fill was at its open
        if (j > at or price is None) and (h >= target if side == 1 else low <= target):
            return side, entry, target
    return side, entry, bars[-1][4]                   # the day's data ends early


def trades(days: list, how: dict, rules: dict, costs: dict | None, both: bool) -> list[tuple]:
    """[(day, side, before costs %, after costs %)]. Without `costs` the two are the same."""
    out, n = [], how["trend_sessions"]
    slip, money = rules["slippage_pct"] / 100, rules["rs_per_trade"]
    for k, (day, bars) in enumerate(days):
        trend = 0
        if n and k > n:
            before, earlier = days[k - 1][1][-1][4], days[k - 1 - n][1][-1][4]
            trend = (before > earlier) - (before < earlier)
        found = one_day(bars, trend, how, rules, both)
        if not found:
            continue
        side, entry, leave = found
        gross = net = side * (leave / entry - 1)
        if costs:
            bought, sold = entry * (1 + side * slip), leave * (1 - side * slip)
            qty = money / entry
            first, second = ("buy", "sell") if side == 1 else ("sell", "buy")
            fees = intraday(qty * bought, first, costs)["total"] + intraday(qty * sold, second, costs)["total"]
            net = (side * qty * (sold - bought) - fees) / money
        out.append((day, side, 100 * gross, 100 * net))
    return out


def study(per_stock, index_rows: list, config: dict) -> list[str]:
    """`per_stock` yields (symbol, minute rows), one stock at a time to keep memory small."""
    rules, costs = config["strategies"]["opening_range"], config["costs"]
    found = {title: [] for title, _, _ in VERSIONS}
    stocks = 0
    for _, rows in per_stock:
        days = days_of(rows)
        stocks += 1
        for title, key, both in VERSIONS:
            found[title] += trades(days, rules[key], rules, costs, both)
    out = [f"Opening-range break, {stocks} stocks. Our reading of a reel's rules. Costs: intraday charges and slippage. "
           "Delisted companies are missing."]
    for title, _, _ in VERSIONS:
        rows, passes = summary(found[title], rules)
        out += [f"{title}: {'PASSES' if passes else 'does not pass'}.", *rows]
    index = days_of(index_rows)
    out.append(f"\n{rules['index']}, before any cost (the index itself cannot be bought):")
    for title, key, both in VERSIONS:
        rows, passes = summary(trades(index, rules[key], rules, None, both), rules)
        out += [f"{title}: {'above zero beyond luck' if passes else 'not above zero beyond luck'}.", *rows]
    return out


def read(store: Store, symbol: str) -> list[tuple]:
    """One stock's minutes, oldest first, in Indian time (they are stored in UTC)."""
    return store.query("select ts + interval 330 minute, open, high, low, close from candles_minute "
                       "where symbol = ? order by ts", symbol)


def main(database: str, out: str) -> None:
    store, config = Store(database), settings.load()
    symbols = [r[0] for r in store.query("select distinct symbol from candles_minute where volume > 0 order by symbol")]

    def per_stock():
        for k, symbol in enumerate(symbols, 1):
            print(f"{k}/{len(symbols)} {symbol}", flush=True)
            yield symbol, read(store, symbol)

    text = study(per_stock(), read(store, config["strategies"]["opening_range"]["index"]), config)
    Path(out).write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))


if __name__ == "__main__":
    main(*sys.argv[1:3])
