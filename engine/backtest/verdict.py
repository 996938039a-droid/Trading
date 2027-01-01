"""Does the combined signal pick better than the current method? News and red flags are not in it:
there is no past record of them.

Run on a copy of the database: uv run python -m engine.backtest.verdict copy.duckdb report.txt
"""

import sys
from bisect import bisect_right
from datetime import date, datetime
from pathlib import Path

from engine import config as settings
from engine.backtest import report, signals, simulate
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily, levels, shapes, verdict

NAMES = {"now": "Current method (chart levels)",
         "buy_only": "Only its picks the combined signal calls buy",
         "not_avoid": "Its picks, leaving out those the signal calls avoid",
         "own": "The combined signal's own picks from the whole pool",
         "own_band": "Own picks, skipping any above the top Bollinger band"}


class Scorer:
    def __init__(self, data: dict, benchmark: dict, config: dict):
        self.data, self.config = data, config
        self.nifty_dates, self.nifty = benchmark["date"], benchmark["close"]
        self.seen: dict = {}

    def rows(self, symbol: str, day) -> list:
        b = self.data[symbol]
        i = bisect_right(b["date"], day)
        return [list(r) for r in zip(*(b[k][max(0, i - 650):i] for k in ("date", "open", "high", "low", "close", "volume")))]

    def __call__(self, symbol: str, day) -> tuple[int, list]:
        if (symbol, day) not in self.seen:
            rows = self.rows(symbol, day)
            points = verdict.read(rows, day, self.nifty[:bisect_right(self.nifty_dates, day)], self.config) if rows else []
            self.seen[symbol, day] = (sum(p for p, _ in points), rows)
        return self.seen[symbol, day]


def above_band(rows: list) -> bool:
    closes = [r[4] for r in rows[-20:]]
    if len(closes) < 20:
        return False
    middle = sum(closes) / 20
    return closes[-1] > middle + 2 * (sum((c - middle) ** 2 for c in closes) / 20) ** 0.5


def own_picks(score: Scorer, market, days: list, say) -> dict:
    """Every liquid stock of the month's pool, each day, that the signal calls buy: best first."""
    rules, out = score.config["strategies"]["verdict"], {}
    for n, day in enumerate(days):
        found = []
        for symbol, strength in market.strength(day).items():
            b = score.data[symbol]
            i = bisect_right(b["date"], day) - 1
            # a stock below its 50-day average cannot gather enough points often enough to be worth reading
            if i < 200 or b["close"][i] < sum(b["close"][i - 49:i + 1]) / 50:
                continue
            total, rows = score(symbol, day)
            if total >= rules["buy_at_least"]:
                atr = ind.atr_all([r[2] for r in rows[-120:]], [r[3] for r in rows[-120:]], [r[4] for r in rows[-120:]])[-1]
                found.append((total, strength, symbol, atr))
        out[day] = [{"symbol": s, "score": 100, "atr": atr} for _, _, s, atr in sorted(found, reverse=True)[:20]]
        for key in [k for k in score.seen if k[1] == day]:
            del score.seen[key]
        if not n % 50:
            say(f"  own picks: {n} of {len(days)} days")
    return out


def test(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    data, benchmark, vix, world = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["backtest"]["start"])
    say("Working out past swing signals (several minutes)")
    picks, moods, _ = signals.candidates(data, benchmark, vix, world, config, first)
    days = [d for d in benchmark["date"] if d >= first]
    score, rules = Scorer(data, benchmark, config), config["strategies"]["verdict"]
    say("Scoring the current method's picks")
    least = config["rules"]["signals"]["min_total_score"]
    picks = {d: [p for p in chosen if (p["score"] or 0) >= least] for d, chosen in picks.items()}
    kept = lambda test_: {d: [p for p in chosen if p["symbol"] in data and test_(score(p["symbol"], d)[0])]
                          for d, chosen in picks.items()}
    variants = {"now": picks, "buy_only": kept(lambda s: s >= rules["buy_at_least"]),
                "not_avoid": kept(lambda s: s > rules["avoid_at_most"])}
    say("Reading every stock's charts (the slow part)")
    market = daily.Market(data, benchmark, config, days)
    variants["own"] = own_picks(score, market, days, say)
    variants["own_band"] = {d: [p for p in chosen if not above_band(score.rows(p["symbol"], d))]
                            for d, chosen in variants["own"].items()}
    spans = [[d for d in days if date.fromisoformat(a) <= d <= date.fromisoformat(b)]
             for a, b in config["strategies"]["test"]["halves"]]
    nifty = [report.benchmark_figures(benchmark, s)["per_year_pct"] for s in spans]
    lines = ["Combined signal on past prices: same chart entry, stop, target, costs, slippage and account for all.",
             "News and red flags are not included. Nifty 50: "
             + ", ".join(f"{s[0].year}-{s[-1].year} {v:+.1f}% a year" for s, v in zip(spans, nifty))]
    for key, chosen in variants.items():
        halves = [simulate.measure(levels.backtest(data, span, chosen, moods, config)) for span in spans]
        lines.append(f"{NAMES[key]}\n    " + " | ".join(
            f"{s[0].year}-{s[-1].year}: {m['per_year_pct']:+.1f}% a year, worst fall {m['max_drawdown_pct']:.0f}%, "
            f"{m['trades']} trades, {m['win_pct']:.0f}% won" for s, m in zip(spans, halves)))
        say(lines[-1])
    return lines


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    text = test(store, config, now, say=lambda line: print(line, flush=True))
    Path(out).write_text("\n".join(text), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
