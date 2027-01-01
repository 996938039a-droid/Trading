"""When a rising stock reaches a level, does it turn back more often than at any other price?

Each kind of level is compared with an ordinary price the same distance away, which has no
meaning on the chart. Only candles up to the decision day choose the levels.

Run on a copy of the database: uv run python -m engine.backtest.stall copy.duckdb data/stall_study.json
"""

import json
import sys
from datetime import date, datetime
from pathlib import Path

from engine import config as settings
from engine.backtest import report
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily, lines

PLAIN = (0.5, 1.0, 2.0, 3.0, 4.0, 5.0)      # distances of the ordinary prices, in daily ranges


def outcome(high: list, low: list, close: list, i: int, level: float, atr: float, c: dict) -> str | None:
    """'missed', 'turned', 'through' or 'stayed'. None when there is not enough history after day i."""
    end = i + c["reach_days"] + c["after_days"]
    if end >= len(close):
        return None
    reached = next((k for k in range(i + 1, i + c["reach_days"] + 1) if high[k] >= level), None)
    if reached is None:
        return "missed"
    gap = c["break_atr"] * atr
    for k in range(reached, reached + c["after_days"] + 1):
        if close[k] >= level + gap:
            return "through"
        if k > reached and low[k] <= level - gap:     # the day it arrived may have been low before reaching it
            return "turned"
    return "stayed"


def nearest(distance: float) -> float:
    return min(PLAIN, key=lambda d: abs(d - distance))


def add(tally: dict, key, result: str) -> None:
    tally.setdefault(key, {"missed": 0, "turned": 0, "through": 0, "stayed": 0})[result] += 1


def study(data: dict, config: dict, halves: list, say=print) -> dict:
    c = config["strategies"]["stall"]
    real, plain = {}, {}                              # (half, kind) and (half, distance)
    for n, (symbol, s) in enumerate(sorted(data.items())):
        high, low, close, days = s["high"], s["low"], s["close"], s["date"]
        if len(close) < 300:
            continue
        atrs, last = ind.atr_all(high, low, close), -c["reach_days"]
        for i in range(252, len(close)):
            if i - last < c["reach_days"] or lines.run_size(high, low, close, i, atrs[i], c) is None:
                continue
            half = next((h for h, (a, b) in enumerate(halves) if a <= days[i] <= b), None)
            if half is None or outcome(high, low, close, i, close[i], atrs[i], c) is None:
                continue
            last = i
            for d in PLAIN:
                add(plain, (half, d), outcome(high, low, close, i, close[i] + d * atrs[i], atrs[i], c))
            for kind, level in lines.above(high, low, close, i, atrs[i], config):
                add(real, (half, kind, nearest((level - close[i]) / atrs[i])), outcome(high, low, close, i, level, atrs[i], c))
        if not n % 200:
            say(f"  {n} of {len(data)} stocks")
    return summarise(real, plain, len(halves), c)


def summarise(real: dict, plain: dict, halves: int, c: dict) -> dict:
    """Per kind: how often reached, then how often it turned back, beside ordinary prices as far away."""
    kinds = {}
    for kind in sorted({k for _, k, _ in real}):
        periods = []
        for h in range(halves):
            rows = {d: t for (half, k, d), t in real.items() if half == h and k == kind}
            total = sum(sum(t.values()) for t in rows.values())
            reached = {d: sum(t.values()) - t["missed"] for d, t in rows.items()}
            met = sum(reached.values())
            if not met:
                continue
            # what ordinary prices did, weighted by how far away this kind of level usually was
            chance = sum(reached[d] * plain[h, d]["turned"] / max(1, sum(plain[h, d].values()) - plain[h, d]["missed"])
                         for d in rows) / met
            periods.append({"times": total, "reached_pct": 100 * met / total,
                            "turned_pct": 100 * sum(t["turned"] for t in rows.values()) / met,
                            "through_pct": 100 * sum(t["through"] for t in rows.values()) / met,
                            "chance_pct": 100 * chance})
        if periods:
            kinds[kind] = {"periods": periods, "means_something": len(periods) == halves and all(
                p["turned_pct"] - p["chance_pct"] >= c["beats_chance_by_pct"] for p in periods)}
    return kinds


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    say = lambda line: print(line, flush=True)
    data, *_ = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    halves = [(date.fromisoformat(a), date.fromisoformat(b)) for a, b in config["strategies"]["test"]["halves"]]
    kinds = study(data, config, halves, say)
    Path(out).write_text(json.dumps({"ran": str(now.date()), "halves": config["strategies"]["test"]["halves"], "kinds": kinds},
                                    indent=1), encoding="utf-8")
    for kind, found in kinds.items():
        say(f"{kind}{' [beats chance in both]' if found['means_something'] else ''}")
        for p in found["periods"]:
            say(f"    reached {p['reached_pct']:.0f}% of {p['times']} times; then turned back {p['turned_pct']:.0f}% "
                f"(ordinary price {p['chance_pct']:.0f}%), went through {p['through_pct']:.0f}%")


if __name__ == "__main__":
    main(*sys.argv[1:3])
