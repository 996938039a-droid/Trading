"""Past test of the owner's speeding-up strategy and its two comparisons. Rules in docs/DECISIONS.md, written first.

Run on a copy of the database: uv run python -m engine.backtest.speedup copy.duckdb report.txt
"""

import sys
from datetime import date, datetime
from pathlib import Path

from engine import config as settings
from engine.backtest import report
from engine.backtest.candidates import MONTHLY, rotate
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import curve, daily

VERSIONS = (("Half when the speed-up stops, the rest when the average turns flat", {}),
            ("Sell everything when the speed-up stops", {"sell_all_on_fade": True}),
            ("First version, buying even while the average is still flat or falling", {"need_rising": False}))


def test(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    data, benchmark, _, _ = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["strategies"]["test"]["halves"][0][0])
    days = [d for d in benchmark["date"] if d >= first]
    market = daily.Market(data, benchmark, config, days)
    pool, sectors, rules = daily.pool_curve(market, days), curve.sectors_of(store), config["strategies"]["curve"]["speedup"]
    lines = ["Speeding up of the 20-day average. After costs and slippage. Delisted companies are missing."]
    for title, change in VERSIONS:
        say(f"Testing: {title}")
        result = curve.backtest(rules | change, market, days, sectors, config)
        lines.append(f"{title}\n    {daily.describe(daily.judge(result, pool, benchmark, config))}")
        say(lines[-1])
    momentum = daily.judge(rotate("momentum", MONTHLY["momentum"], market, days, config), pool, benchmark, config)
    lines.append(f"Plain momentum, to compare\n    {daily.describe(momentum)}")
    return lines


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    text = test(store, config, now, say=lambda line: print(line, flush=True))
    Path(out).write_text("\n".join(text), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
