"""What is each signal of the combined signal worth, and does weighting them by that help?

Each stock of the month's pool, each day: the signals as the page would have read them, then the
return over the following sessions against the average of the other stocks that day. Weights are
chosen from the earlier period only, by the rule in config/strategies.yaml (`weights:`), and then
tried on the later one. News and red flags are left out: there is no past record of them.

Run on a copy of the database: uv run python -m engine.backtest.weights copy.duckdb report.txt
"""

import pickle
import sys
from bisect import bisect_right
from datetime import date, datetime
from pathlib import Path

from engine import config as settings
from engine import learn
from engine.backtest import report, signals, simulate
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily, levels, verdict

# signal: (tag when it points up, tag when it points down). A flag has only the first.
SIGNALS = {"trend": ("uptrend", "downtrend"), "daily pattern": ("daily_up", "daily_down"),
           "weekly pattern": ("weekly_up", "weekly_down"), "last three candles": ("candles_up", "candles_down"),
           "3-month strength": ("stronger", "weaker"), "volume": ("volume_up", "volume_down"),
           "Nifty below its average": ("market_down", None), "above the top envelope line": ("above_envelope", None),
           "above the top Bollinger band only": ("above_bollinger", None)}
MARKET_WIDE = {"Nifty below its average"}      # the same for every stock on a day, so compared across days


_SAME: dict = {}


def once(found: dict) -> dict:
    """One shared copy of each set of readings: there are millions of samples and few distinct sets."""
    return _SAME.setdefault(tuple(found.items()), found)


def read_day(score_rows, data, nifty_dates, nifty, config, symbols, day, hold: int) -> list[dict]:
    found = []
    for symbol in symbols:
        b = data[symbol]
        i = bisect_right(b["date"], day) - 1
        if i < 200 or b["date"][i] != day or i + hold >= len(b["close"]) or not b["open"][i + 1]:
            continue
        rows = score_rows(symbol, i)
        points = verdict.read(rows, day, nifty[:bisect_right(nifty_dates, day)], config)
        sides = {tag: 1 for tag in learn.tags(points) if not tag.startswith("volume")}
        if heavy := verdict.volume_sign(rows, config["strategies"]["verdict"]["volume_times"]):
            sides["volume_up" if heavy > 0 else "volume_down"] = 1
        values = {name: 1 if up in sides else -1 if down and down in sides else 0 for name, (up, down) in SIGNALS.items()}
        # a pattern counts double in the points once it has broken out
        strong = {name: 2 for p, text in points for name in ("daily pattern", "weekly pattern")
                  if text.lower().startswith(name) and abs(p) >= 2 * abs(config["strategies"]["verdict"]["points"][name.replace(" ", "_")])}
        recent = rows[-120:]
        found.append({"symbol": symbol, "values": once(values), "double": once(strong), "score": sum(p for p, _ in points),
                      "ahead": 100 * (b["close"][i + hold] / b["open"][i + 1] - 1),
                      "atr": ind.atr_all([r[2] for r in recent], [r[3] for r in recent], [r[4] for r in recent])[-1]})
    if found:
        average = sum(f["ahead"] for f in found) / len(found)
        for f in found:
            f["excess"] = f["ahead"] - average
    return found


def mean(values: list) -> float | None:
    return sum(values) / len(values) if values else None


def gap(samples: dict, name: str, days: list) -> dict:
    """Up against down (or against without) for one signal, with a standard error from monthly figures."""
    flag = SIGNALS[name][1] is None
    key = "ahead" if name in MARKET_WIDE else "excess"
    months: dict = {}
    for day in days:
        for s in samples.get(day, []):
            value = s["values"][name]
            side = "up" if value == 1 else "down" if value == -1 else "none"
            months.setdefault((day.year, day.month), {"up": [], "down": [], "none": []})[side].append(s[key])
    sides = {k: [x for m in months.values() for x in m[k]] for k in ("up", "down", "none")}
    other = "none" if flag else "down"
    if name in MARKET_WIDE:      # whole months are above or below: compare the months
        high = [mean(m["up"]) for m in months.values() if m["up"]]
        low = [mean(m["none"]) for m in months.values() if not m["up"] and m["none"]]
        spread, error = None, None
        if len(high) > 2 and len(low) > 2:
            spread = mean(high) - mean(low)
            error = (variance(high) / len(high) + variance(low) / len(low)) ** 0.5
    else:
        monthly = [mean(m["up"]) - mean(m[other]) for m in months.values() if m["up"] and m[other]]
        spread, error = (mean(monthly), (variance(monthly) / len(monthly)) ** 0.5) if len(monthly) > 2 else (None, None)
    return {"spread": spread, "error": error, "flag": flag,
            "counts": {k: len(v) for k, v in sides.items()}, "means": {k: mean(v) for k, v in sides.items()}}


def variance(values: list) -> float:
    middle = mean(values)
    return sum((v - middle) ** 2 for v in values) / (len(values) - 1)


def weight(found: dict, rules: dict) -> int:
    """Points from one period: negative when pointing up went with doing worse."""
    spread, error = found["spread"], found["error"]
    if spread is None or abs(spread) < rules["standard_errors"] * error:
        return 0
    size = 2 if abs(spread) >= rules["two_points_pct"] else 1 if abs(spread) >= rules["one_point_pct"] else 0
    return size if spread > 0 else -size


def weighted(sample: dict, weights: dict) -> int:
    return sum(weights[name] * value * sample["double"].get(name, 1) for name, value in sample["values"].items())


def same_share(samples: dict, days: list, weights: dict, current: dict) -> dict:
    """Thresholds for the weighted score that call as many buys, avoids and exits as today's do."""
    old, new = [], []
    for day in days:
        for s in samples.get(day, []):
            old.append(s["score"])
            new.append(weighted(s, weights))
    new.sort()
    out = {}
    for name, above in (("buy_at_least", True), ("avoid_at_most", False), ("exit_at_most", False)):
        share = sum((x >= current[name]) if above else (x <= current[name]) for x in old) / len(old)
        steps = sorted(set(new))
        covered = lambda t: (len(new) - bisect_right(new, t - 1)) / len(new) if above else bisect_right(new, t) / len(new)
        out[name] = min(steps, key=lambda t: abs(covered(t) - share))
    return out


def groups(samples: dict, days: list, score, thresholds: dict) -> str:
    """How the stocks in each call did afterwards. Buy and avoid are separate from exit and hold."""
    calls = {"Buy": lambda x: x >= thresholds["buy_at_least"], "Avoid": lambda x: x <= thresholds["avoid_at_most"],
             "Exit": lambda x: x <= thresholds["exit_at_most"], "Hold": lambda x: x > thresholds["exit_at_most"]}
    rows = [s for day in days for s in samples.get(day, [])]
    parts = []
    for name, test in calls.items():
        chosen = [s["excess"] for s in rows if test(score(s))]
        parts.append(f"{name} {mean(chosen):+.2f}% ({100 * len(chosen) / len(rows):.0f}% of cases)" if chosen else f"{name} none")
    return ", ".join(parts)


def picks(samples: dict, score, threshold: int) -> dict:
    out = {}
    for day, rows in samples.items():
        found = sorted(((score(s), s["strength"], s["symbol"], s["atr"]) for s in rows if score(s) >= threshold), reverse=True)
        out[day] = [{"symbol": symbol, "score": 100, "atr": atr} for _, _, symbol, atr in found[:20]]
    return out


def test(store: Store, config: dict, now: datetime, cache: Path | None = None, say=print) -> list[str]:
    data, benchmark, vix, world = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["backtest"]["start"])
    rules, current = config["strategies"]["weights"], config["strategies"]["verdict"]
    hold = rules["hold_sessions"]
    days = [d for d in benchmark["date"] if d >= first]
    market = daily.Market(data, benchmark, config, days)
    if cache and cache.is_file():
        samples = pickle.loads(cache.read_bytes())
    else:
        say("Reading every stock's charts for every day (the slow part)")
        rows = lambda symbol, i: [list(r) for r in zip(*(data[symbol][k][max(0, i - 649):i + 1]
                                                          for k in ("date", "open", "high", "low", "close", "volume")))]
        samples = {}
        for n, day in enumerate(days):
            strength = market.strength(day)
            samples[day] = read_day(rows, data, benchmark["date"], benchmark["close"], config, strength, day, hold)
            for s in samples[day]:
                s["strength"] = strength[s["symbol"]]
            if not n % 50:
                say(f"  {n} of {len(days)} days")
        if cache:
            cache.write_bytes(pickle.dumps(samples))
    spans = [[d for d in days if date.fromisoformat(a) <= d <= date.fromisoformat(b)]
             for a, b in config["strategies"]["test"]["halves"]]
    names = [f"{s[0].year}-{s[-1].year}" for s in spans]
    lines = [f"Each signal: return over the next {hold} sessions, against the other stocks that day.",
             f"Weights come from {names[0]} only; {names[1]} shows whether they hold up.", ""]
    weights = {}
    for name in SIGNALS:
        found = [gap(samples, name, span) for span in spans]
        weights[name] = weight(found[0], rules)
        lines.append(f"{name}: weight {weights[name]:+d} (on the later period alone it would be {weight(found[1], rules):+d})")
        for period, f in zip(names, found):
            shown = ", ".join(f"{side} {f['means'][side]:+.2f}% x{f['counts'][side]}" for side in ("up", "down", "none") if f["counts"][side])
            gap_text = "too few cases" if f["spread"] is None else f"gap {f['spread']:+.2f}% (error {f['error']:.2f})"
            lines.append(f"    {period}: {gap_text}; {shown}")
        say("\n".join(lines[-3:]))
    thresholds = same_share(samples, spans[0], weights, current)
    lines += ["", f"Weighted thresholds, set to call the same share of cases on {names[0]}: {thresholds}", ""]
    versions = {"Combined signal as now": (lambda s: s["score"], current),
                "Combined signal with the new weights": (lambda s: weighted(s, weights), thresholds)}
    moods = {}
    picks_, moods, _ = signals.candidates(data, benchmark, vix, world, config, first)
    for label, (score, limits) in versions.items():
        lines.append(label)
        for period, span in zip(names, spans):
            lines.append(f"    {period}: {groups(samples, span, score, limits)}")
        chosen = picks(samples, score, limits["buy_at_least"])
        halves = [simulate.measure(levels.backtest(data, span, chosen, moods, config)) for span in spans]
        lines.append("    trading its own Buy picks: " + " | ".join(
            f"{p}: {m['per_year_pct']:+.1f}% a year, worst fall {m['max_drawdown_pct']:.0f}%, {m['trades']} trades, "
            f"{m['win_pct']:.0f}% won" for p, m in zip(names, halves)))
        say(lines[-1])
    nifty = [report.benchmark_figures(benchmark, s)["per_year_pct"] for s in spans]
    lines.append("Nifty 50: " + ", ".join(f"{p} {v:+.1f}% a year" for p, v in zip(names, nifty)))
    return lines


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    text = test(store, config, now, cache=Path(out).with_suffix(".samples"), say=lambda line: print(line, flush=True))
    Path(out).write_text("\n".join(text), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
