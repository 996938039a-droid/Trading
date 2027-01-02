"""Past test of a reel's day-trading rules: a dip under VWAP that pushes back up through an EMA.

A study only: nothing here is used for trading. The rules, and which of them are ours because the reel states
none, are in docs/DECISIONS.md, written before any result.

Run on a copy of the database: uv run python -m engine.backtest.vwap_ema copy.duckdb report.txt
"""

import sys
from datetime import date, time
from pathlib import Path

import numpy as np

from engine import config as settings
from engine.backtest.costs import intraday
from engine.features import indicators as ind
from engine.ingest.store import Store

VERSIONS = tuple((f"EMA {n}, {'both ways' if both else 'buying only'}", n, both) for n in (9, 11) for both in (False, True))
OPENS = 9 * 60 + 15


def minutes(text: str) -> int:
    t = time.fromisoformat(text)
    return t.hour * 60 + t.minute


def candles(rows: list[tuple], size: int) -> list[tuple]:
    """(ts, open, high, low, close, volume) minutes, oldest first, to (day, start minute, o, h, l, c, volume, vwap)."""
    out, key, value, volume = [], None, 0.0, 0.0
    day = None
    for ts, o, h, low, c, v in rows:
        at = ts.hour * 60 + ts.minute
        if not OPENS <= at < OPENS + 375:
            continue
        if ts.date() != day:
            day, value, volume = ts.date(), 0.0, 0.0
        value += (h + low + c) / 3 * v
        volume += v
        vwap = value / volume if volume else None
        slot = (day, OPENS + (at - OPENS) // size * size)
        if slot != key:
            key = slot
            out.append([day, slot[1], o, h, low, c, v, vwap])
        else:
            bar = out[-1]
            bar[3], bar[4], bar[5], bar[6], bar[7] = max(bar[3], h), min(bar[4], low), c, bar[6] + v, vwap
    return [tuple(b) for b in out]


def lines(bars: list[tuple], n: int, rules: dict) -> tuple[list, list]:
    """The EMA of closes and ATR short / ATR long for each candle, from that candle and earlier only."""
    close = [b[5] for b in bars]
    high, low = [b[3] for b in bars], [b[4] for b in bars]
    ema = [None] * min(n - 1, len(close)) + ind.ema_series(close, n)
    short = ind.atr_all(high, low, close, rules["atr_short"])
    long = ind.atr_all(high, low, close, rules["atr_long"])
    return ema, [a / b if a is not None and b else None for a, b in zip(short, long)]


def signal(bars: list, ema: list, ratio: list, i: int, rules: dict, both: bool) -> int:
    """1 to buy, -1 to bet on a fall, 0 for nothing, on the close of candle i."""
    day, at, o, high, low, close, _, vwap = bars[i]
    if i == 0 or vwap is None or ema[i - 1] is None or ratio[i] is None or ratio[i] > rules["atr_ratio_at_most"]:
        return 0
    if not minutes(rules["first_signal"]) <= at <= minutes(rules["last_signal"]):
        return 0
    before = bars[i - 1][5]
    if low < vwap and close > max(vwap, ema[i]) and (o <= ema[i] or before <= ema[i - 1]):
        return 1
    if both and high > vwap and close < min(vwap, ema[i]) and (o >= ema[i] or before >= ema[i - 1]):
        return -1
    return 0


def trades(bars: list, ema: list, ratio: list, rules: dict, costs: dict, both: bool) -> list[tuple]:
    """[(day, side, before costs %, after costs %)] for one stock."""
    out, i, n = [], 0, len(bars)
    slip, money, last = rules["slippage_pct"] / 100, rules["rs_per_trade"], minutes(rules["exit_at"])
    day, tries, done = None, 0, False
    while i < n - 1:
        if bars[i][0] != day:
            day, tries, done = bars[i][0], 0, False
        side = 0 if done else signal(bars, ema, ratio, i, rules, both)
        if not side or bars[i + 1][0] != day or bars[i + 1][1] >= last:
            i += 1
            continue
        entry = bars[i + 1][2]
        j, leave = i + 1, None
        while leave is None:
            if (bars[j][5] - ema[j]) * side < 0 and j + 1 < n and bars[j + 1][0] == day:
                j += 1
                leave = bars[j][2]
            elif j + 1 >= n or bars[j + 1][0] != day:
                leave = bars[j][5]                      # the day's data ends early
            elif bars[j + 1][1] >= last:
                j += 1
                leave = bars[j][2]
            else:
                j += 1
        gross = side * (leave / entry - 1)
        bought, sold = entry * (1 + side * slip), leave * (1 - side * slip)
        qty = money / entry
        first, second = ("buy", "sell") if side == 1 else ("sell", "buy")
        fees = intraday(qty * bought, first, costs)["total"] + intraday(qty * sold, second, costs)["total"]
        net = (side * qty * (sold - bought) - fees) / money
        out.append((day, side, 100 * gross, 100 * net))
        tries += 1
        done = net > 0 or tries > rules["extra_tries_after_loss"]
        i = j
    return out


def chance(days: np.ndarray, net: np.ndarray, resamples: int, seed: int = 1) -> float:
    """Share of histories, reshuffled by whole days, whose average trade is not above zero."""
    if len(net) == 0:
        return 1.0
    _, at = np.unique(days, return_inverse=True)
    total, count = np.bincount(at, weights=net), np.bincount(at)
    rng = np.random.default_rng(seed)
    worse = 0
    for _ in range(resamples):
        pick = rng.integers(0, len(total), len(total))
        worse += total[pick].sum() <= 0
    return worse / resamples


def summary(found: list, rules: dict) -> tuple[list[str], bool]:
    """One line a period, and whether the version passes."""
    out, passes = [], True
    days = np.array([t[0].toordinal() for t in found])
    gross, net = (np.array([t[k] for t in found]) for k in (2, 3))
    for first, last in rules["periods"]:
        inside = (days >= date.fromisoformat(first).toordinal()) & (days <= date.fromisoformat(last).toordinal())
        if not inside.any():
            out.append(f"    from {first[:4]}: no trades")
            passes = False
            continue
        g, x = gross[inside], net[inside]
        luck = chance(days[inside], x, rules["resamples"])
        passes = passes and x.mean() > 0 and luck < 0.05
        out.append(f"    from {first[:4]}: {len(x):,} trades, {100 * (x > 0).mean():.0f}% won after costs; average per trade "
                   f"{g.mean():+.3f}% before costs, {x.mean():+.3f}% after; all trades together "
                   f"Rs {x.sum() / 100 * rules['rs_per_trade']:+,.0f} on Rs {rules['rs_per_trade']:,} each; luck {luck:.3f}")
    return out, passes


def study(per_stock, config: dict) -> list[str]:
    """`per_stock` yields (symbol, minute rows), one stock at a time to keep memory small."""
    rules, costs = config["strategies"]["vwap_ema"], config["costs"]
    found = {title: [] for title, _, _ in VERSIONS}
    stocks = 0
    for _, rows in per_stock:
        bars = candles(rows, rules["minutes"])
        stocks += 1
        drawn = {n: lines(bars, n, rules) for n in rules["ema"]}
        for title, n, both in VERSIONS:
            found[title] += trades(bars, *drawn[n], rules, costs, both)
    out = [f"VWAP and EMA on {rules['minutes']}-minute candles, {stocks} stocks. Our reading of a reel's rules. "
           "Costs: intraday charges and slippage. Delisted companies are missing."]
    for title, _, _ in VERSIONS:
        rows, passes = summary(found[title], rules)
        out += [f"{title}: {'PASSES' if passes else 'does not pass'}.", *rows]
    return out


def read(store: Store, symbol: str) -> list[tuple]:
    """One stock's minutes, oldest first, in Indian time (they are stored in UTC)."""
    return store.query("select ts + interval 330 minute, open, high, low, close, volume from candles_minute "
                       "where symbol = ? and volume > 0 order by ts", symbol)


def main(database: str, out: str) -> None:
    store, config = Store(database), settings.load()
    symbols = [r[0] for r in store.query("select distinct symbol from candles_minute where volume > 0 order by symbol")]

    def per_stock():
        for k, symbol in enumerate(symbols, 1):
            print(f"{k}/{len(symbols)} {symbol}", flush=True)
            yield symbol, read(store, symbol)

    text = study(per_stock(), config)
    Path(out).write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))


if __name__ == "__main__":
    main(*sys.argv[1:3])
