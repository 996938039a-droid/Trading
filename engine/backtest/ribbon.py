"""Past test of a band between the 200-day EMA of highs and of closes (the "PB EMA" indicator).

The study of 2 January 2027; the best version now runs with fake money (`pb_ema`). The buy and sell rules are ours, because the indicator's
page states none. They are in docs/DECISIONS.md and config/strategies.yaml, written before any result.

Run on a copy of the database: uv run python -m engine.backtest.ribbon copy.duckdb report.txt
"""

import sys
from datetime import date, datetime
from pathlib import Path

from engine import config as settings
from engine.backtest import report
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily
from engine.strategies.patterns import band_lines, pb_ema

VERSIONS = (("First touch, sell on a close below the band", False, False),
            ("First touch, target twice the risk", False, True),
            ("Second touch, sell on a close below the band", True, False),
            ("Second touch, target twice the risk", True, True))


def chooser(second: bool, target: bool):
    """`daily.decide` for one version of the band rules."""
    def decide(name, market, day, held, rules):
        rules = rules | {"second_touch": second}
        orders = []
        for symbol in held:
            s = market.stocks[symbol]
            i = s.index.get(day)
            if i is not None and (line := band_lines(s, rules["average"])["bottom"][i]) is not None and s.close[i] < line:
                orders.append({"symbol": symbol, "side": "sell", "why": "closed below the band"})
        if not market.open_for_buys(day):
            return orders
        for symbol, strength in sorted(market.strength(day).items(), key=lambda kv: (-kv[1], kv[0])):
            if symbol in held:
                continue
            s = market.stocks[symbol]
            i = s.index[day]
            if found := pb_ema(s, i, rules):
                close = s.close[i]
                orders.append({"symbol": symbol, "side": "buy", "close": close, "score": strength, **found,
                               "target": close + rules["target_r"] * (close - found["stop"]) if target else None})
        return orders

    return decide


def study(market, pool: list, benchmark: dict, days: list, config: dict, say=print) -> list[str]:
    rules = config["strategies"]["daily"]["pb_ema"]
    rows = []
    for title, second, target in VERSIONS:
        say(f"Testing: {title}")
        result = daily.backtest("pb_ema", rules, market, days, config, choose=chooser(second, target))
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
