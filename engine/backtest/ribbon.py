"""Past test of a band between the 200-day EMA of highs and of closes (the "PB EMA" indicator).

A study only: nothing here is used for trading. The buy and sell rules are ours, because the indicator's
page states none. They are in docs/DECISIONS.md and config/strategies.yaml, written before any result.

Run on a copy of the database: uv run python -m engine.backtest.ribbon copy.duckdb report.txt
"""

import sys
from datetime import date, datetime
from pathlib import Path

from engine import config as settings
from engine.backtest import report
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily

VERSIONS = (("First touch, sell on a close below the band", False, False),
            ("First touch, target twice the risk", False, True),
            ("Second touch, sell on a close below the band", True, False),
            ("Second touch, target twice the risk", True, True))


def lines(s, rules: dict) -> dict:
    """The band and ATR for one stock. Each value uses that day and earlier only."""
    n = rules["average"]
    pad = [None] * min(n - 1, len(s.close))
    return {"top": pad + ind.ema_series(s.high, n), "bottom": pad + ind.ema_series(s.close, n),
            "atr": ind.atr_all(s.high, s.low, s.close)}


def setup(s, f: dict, i: int, rules: dict, second: bool) -> dict | None:
    """A buy signal on session i: {"stop"}, or None."""
    top, bottom, back = f["top"], f["bottom"], max(rules["held_of"], rules["rising_over"], rules["earlier_touch_from"])
    if i < back or bottom[i - back] is None or not f["atr"][i]:
        return None
    if bottom[i] <= bottom[i - rules["rising_over"]] or not (s.low[i] <= top[i] < s.close[i]):
        return None
    if sum(s.close[k] > top[k] for k in range(i - rules["held_of"], i)) < rules["held_at_least"]:
        return None
    if second and not any(s.low[k] <= top[k]
                          for k in range(i - rules["earlier_touch_from"], i - rules["earlier_touch_to"] + 1)):
        return None
    return {"stop": bottom[i] - rules["stop_atr"] * f["atr"][i]}


def chooser(second: bool, target: bool):
    """`daily.decide` for one version of the band rules."""
    cache = {}

    def decide(name, market, day, held, rules):
        def of(symbol):
            if symbol not in cache:
                cache[symbol] = lines(market.stocks[symbol], rules)
            return cache[symbol]

        orders = []
        for symbol in held:
            s = market.stocks[symbol]
            i = s.index.get(day)
            if i is not None and (line := of(symbol)["bottom"][i]) is not None and s.close[i] < line:
                orders.append({"symbol": symbol, "side": "sell", "why": "closed below the band"})
        if not market.open_for_buys(day):
            return orders
        for symbol, strength in sorted(market.strength(day).items(), key=lambda kv: (-kv[1], kv[0])):
            if symbol in held:
                continue
            s = market.stocks[symbol]
            i = s.index[day]
            if found := setup(s, of(symbol), i, rules, second):
                close = s.close[i]
                orders.append({"symbol": symbol, "side": "buy", "close": close, "score": strength, **found,
                               "target": close + rules["target_r"] * (close - found["stop"]) if target else None})
        return orders

    return decide


def study(market, pool: list, benchmark: dict, days: list, config: dict, say=print) -> list[str]:
    rules = config["strategies"]["ribbon"]
    rows = []
    for title, second, target in VERSIONS:
        say(f"Testing: {title}")
        result = daily.backtest("ribbon", rules, market, days, config, choose=chooser(second, target))
        rows.append((title, daily.judge(result, pool, benchmark, config)))
        say("  " + daily.describe(rows[-1][1]))
    out = ["PB EMA band (200-day EMA of highs and of closes). Our buy and sell rules. After costs and slippage. "
           "Delisted companies are missing.", *(f"{title}\n    {daily.describe(r)}" for title, r in rows)]
    judged = [(title, r) for title, r in rows if len(r["halves"]) == 2]
    if judged:
        title, picked = max(judged, key=lambda row: row[1]["halves"][0]["per_year"])
        first, second_half = picked["halves"]
        out.append(f"Picked on {first['from']}-{first['to']}: {title}. It then made {second_half['per_year']:+.1f}% a year "
                   f"in {second_half['from']}-{second_half['to']} (Nifty {second_half['nifty']:+.1f}%, the same stocks "
                   f"held equally {second_half['pool']:+.1f}%).")
    return out


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    data, benchmark, _, _ = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["strategies"]["test"]["halves"][0][0])
    days = [d for d in benchmark["date"] if d >= first]
    market = daily.Market(data, benchmark, config, days)
    text = study(market, daily.pool_curve(market, days), benchmark, days, config,
                 say=lambda line: print(line, flush=True))
    Path(out).write_text("\n".join(text), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
