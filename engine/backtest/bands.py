"""Do Bollinger Bands or a moving-average envelope improve the entry, stop or target?

A study only: nothing here is used for trading. The settings are the textbook ones and were fixed
before any result was seen, so no part of the price history was used to tune them:
20 candles; Bollinger at 2 standard deviations; envelope 3% on daily candles, 1% on 1-minute candles.

Run on a copy of the database: uv run python -m engine.backtest.bands copy.duckdb report.txt
"""

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from engine import config as settings
from engine.backtest import report, signals, simulate
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.intraday import desk, runner
from engine.regime import history as regime_history
from engine.strategies import daily, levels

CANDLES, DEVIATIONS, DAILY_PCT, MINUTE_PCT = 20, 2.0, 3.0, 1.0


def bands(closes: list, kind: str, pct: float) -> tuple[float, float, float] | None:
    """(lower, middle, upper) from the last 20 closes."""
    recent = closes[-CANDLES:]
    if len(recent) < CANDLES:
        return None
    middle = sum(recent) / CANDLES
    half = (DEVIATIONS * (sum((c - middle) ** 2 for c in recent) / CANDLES) ** 0.5
            if kind == "bollinger" else middle * pct / 100)
    return middle - half, middle, middle + half


def swing_levels(original, kind: str, use: str):
    """The chart-level function with one thing changed."""
    def changed(high, low, close, i, atr, c):
        found = original(high, low, close, i, atr, c)
        band = bands(close[max(0, i + 1 - CANDLES):i + 1], kind, DAILY_PCT)
        if not found or not band:
            return found
        lower, middle, upper = band
        entry, stop = found["entry"], found["stop"]
        if use == "skip":                       # do not buy what is already stretched
            return None if close[i] > upper else found
        if use == "stop":
            at = max(lower, entry * (1 - c["max_stop_pct"] / 100))
            return found | {"stop": at} if at < entry - c["min_stop_atr"] * atr else found
        if use == "target":
            return found | {"target": upper} if upper >= entry + (entry - stop) else found
        # "dip": wait for a fall to the middle line instead of a breakout
        under = max(lower * (1 - c["support_buffer_pct"] / 100), middle * (1 - c["max_stop_pct"] / 100))
        if not close[i] > middle > under:
            return None
        return found | {"entry": middle, "stop": under, "target": upper, "when": "below"}
    return changed


def minute_levels(original, kind: str, use: str):
    """The intraday chart function with one thing changed, from the last 20 finished minutes."""
    def changed(past, found, before, config):
        entry, stop, target, pattern = original(past, found, before, config)
        band = bands([b["close"] for b in past], kind, MINUTE_PCT)
        if band:
            lower, _, upper = band
            least = config["strategies"]["levels"]["intraday"]["min_stop_pct"] / 100
            if use == "skip" and past[-1]["close"] > upper:
                entry = float("inf")
            elif use == "stop" and lower <= entry * (1 - least):
                stop = lower
            elif use == "target" and upper >= entry + (entry - stop):
                target = upper
        return entry, stop, target, pattern
    return changed


SWING = [("Chart levels as now", None, None)] + [
    (f"{name}: {words}", kind, use) for kind, name in (("bollinger", "Bollinger"), ("envelope", "Envelope"))
    for use, words in (("skip", "skip if above the top line"), ("stop", "stop at the bottom line"),
                       ("target", "target at the top line"), ("dip", "buy the fall to the middle line"))]
INTRADAY = [v for v in SWING if v[2] != "dip"]


def swing(store: Store, config: dict, now: datetime, say) -> list[str]:
    data, benchmark, vix, world = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["backtest"]["start"])
    say("Working out past swing signals (several minutes)")
    picks, moods, _ = signals.candidates(data, benchmark, vix, world, config, first)
    days = [d for d in benchmark["date"] if d >= first]
    spans = [[d for d in days if date.fromisoformat(a) <= d <= date.fromisoformat(b)]
             for a, b in config["strategies"]["test"]["halves"]]
    original, results = levels.levels, []
    try:
        for name, kind, use in SWING:
            levels.levels = swing_levels(original, kind, use) if kind else original
            results.append((name, [simulate.measure(levels.backtest(data, span, picks, moods, config)) for span in spans]))
            say(f"  swing: {name}")
    finally:
        levels.levels = original
    lines = ["SWING: same signals, costs, slippage and account. Each method over two separate periods.",
             "Nifty 50: " + ", ".join(f"{s[0].year}-{s[-1].year} {report.benchmark_figures(benchmark, s)['per_year_pct']:+.1f}% a year"
                                      for s in spans)]
    base = results[0][1]
    for name, halves in results:
        cells = " | ".join(f"{s[0].year}-{s[-1].year}: {m['per_year_pct']:+.1f}% a year, worst fall {m['max_drawdown_pct']:.0f}%, "
                           f"{m['trades']} trades, {m['win_pct']:.0f}% won" for s, m in zip(spans, halves))
        better = name != results[0][0] and all(m["per_year_pct"] > b["per_year_pct"] and
                                               m["max_drawdown_pct"] <= b["max_drawdown_pct"] for m, b in zip(halves, base))
        lines.append(f"{name}{' [BETTER in both]' if better else ''}\n    {cells}")
    return lines


def intraday(store: Store, config: dict, now: datetime, say) -> list[str]:
    moods = regime_history.build(store, config, utc(now))
    symbols = runner.pool(store)
    days = [r[0] for r in store.query("select distinct cast(ts as date) from candles_minute where ts < ? order by 1", utc(now))]
    if not days:
        return ["INTRADAY: no minute prices stored."]
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    money = [float(start) for _ in INTRADAY]
    trades = [[] for _ in INTRADAY]
    original = desk.chart
    try:
        for n, day in enumerate(days):
            bars = runner.day_bars(store, runner.allowed(store, config, symbols, day), day)
            before = runner.earlier(store, symbols, day, config)
            known = sorted(d for d in moods if d < day)
            for k, (_, kind, use) in enumerate(INTRADAY):
                desk.chart = minute_levels(original, kind, use) if kind else original
                result = desk.run_day(bars, before, config, money[k], moods[known[-1]] if known else None, kind="levels")
                money[k] += result["pnl"]
                trades[k] += [t | {"half": n >= len(days) // 2} for t in result["trades"]]
            if not n % 20:
                say(f"  intraday: {n} of {len(days)} days")
    finally:
        desk.chart = original
    lines = [f"INTRADAY: replay of {len(days)} days, {days[0]} to {days[-1]}, split into an earlier and a later half."]
    base = [sum(t["pnl"] for t in trades[0] if t["half"] == h) for h in (False, True)]
    for k, (name, _, _) in enumerate(INTRADAY):
        halves = [sum(t["pnl"] for t in trades[k] if t["half"] == h) for h in (False, True)]
        wins = sum(t["pnl"] > 0 for t in trades[k])
        better = k > 0 and all(a > b for a, b in zip(halves, base))
        lines.append(f"{name}{' [BETTER in both]' if better else ''}\n    result Rs {money[k] - start:+,.0f} "
                     f"(earlier {halves[0]:+,.0f}, later {halves[1]:+,.0f}), {len(trades[k])} trades, "
                     f"{100 * wins / len(trades[k]) if trades[k] else 0:.0f}% won, "
                     f"charges Rs {sum(t['charges'] for t in trades[k]):,.0f}")
    return lines


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    say = lambda line: print(line, flush=True)
    text = []
    for part in (intraday, swing):
        text += part(store, config, now, say) + [""]
        Path(out).write_text("\n".join(text), encoding="utf-8")      # kept even if the next part fails
    say("\n".join(text))


if __name__ == "__main__":
    main(*sys.argv[1:3])
