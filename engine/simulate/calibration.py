"""Were the chances honest? Predict past signals using only earlier data, then see what happened."""

import zlib
from datetime import date, datetime

import numpy as np

from engine.backtest import report, signals
from engine.ingest.store import Store

from . import paths
from .engine import exits


def forecast(steps: np.ndarray, days: list, moods: dict, day: date, mood: str, close: float, atr: float,
             config: dict, rules: dict, seed) -> float | None:
    """Chance of reaching the target, using only days up to and including the signal day."""
    sim = config["simulator"]
    known = np.array([d <= day for d in days], dtype=bool)
    history = steps[known & np.array([moods.get(d) == mood for d in days], dtype=bool)]
    if len(history) < sim["min_observations"]:
        history = steps[known]
    if len(history) < sim["min_observations"]:
        return None
    drawn = paths.draw(history, sim["calibration"]["paths"], rules["max_sessions"], sim["block_days"],
                       np.random.default_rng(seed))
    result = paths.walk(paths.prices(drawn, close), close, atr,
                        slip=config["backtest"]["slippage_pct"] / 100, **rules)
    why = result["why"][result["taken"]]
    return float(np.mean(why == "target")) if len(why) else None


def table(pairs: list[tuple[float, bool]]) -> tuple[list[str], float]:
    """A reliability table and the average gap in points between said and happened."""
    lines = [f"{'predicted':<12}{'signals':>9}{'said':>8}{'happened':>10}"]
    gap = 0.0
    for low in range(0, 100, 10):
        inside = [(p, hit) for p, hit in pairs if low <= 100 * p < low + 10 or (low == 90 and p == 1)]
        if not inside:
            continue
        said = 100 * sum(p for p, _ in inside) / len(inside)
        happened = 100 * sum(hit for _, hit in inside) / len(inside)
        gap += abs(said - happened) * len(inside) / len(pairs)
        lines.append(f"{f'{low}-{low + 10}%':<12}{len(inside):>9}{said:>7.0f}%{happened:>9.0f}%")
    return lines, gap


def run(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    start = date.fromisoformat(config["backtest"]["start"])
    say("Loading prices")
    data, benchmark, vix, world = report.load(store, config, now)
    say("Working out past signals (several minutes)")
    picks, moods, _ = signals.candidates(data, benchmark, vix, world, config, start)
    every = [(day, p) for day in sorted(picks) for p in picks[day]]
    rng = np.random.default_rng(config["simulator"]["seed"])
    size = min(config["simulator"]["calibration"]["signals"], len(every))
    chosen = [every[i] for i in sorted(rng.choice(len(every), size=size, replace=False))]
    say(f"Forecasting {size} past signals")
    rules, slip = exits(config), config["backtest"]["slippage_pct"] / 100
    cache, pairs = {}, []
    for day, pick in chosen:
        symbol = pick["symbol"]
        bars = data[symbol]
        if symbol not in cache:
            cache[symbol] = paths.ratios(bars)
        i = bars["date"].index(day)
        after = slice(i + 1, i + 1 + rules["max_sessions"])
        if len(bars["date"][after]) < rules["max_sessions"]:
            continue  # the outcome is not known yet
        said = forecast(*cache[symbol], moods, day, moods[day], pick["close"], pick["atr"], config, rules,
                        [config["simulator"]["seed"], zlib.crc32(f"{symbol} {day}".encode())])
        real = np.array([[[bars[k][j] for k in ("open", "high", "low", "close")] for j in range(after.start, after.stop)]])
        outcome = paths.walk(real, pick["close"], pick["atr"], slip=slip, **rules)
        if said is not None and outcome["taken"][0]:
            pairs.append((said, bool(outcome["why"][0] == "target")))
    if not pairs:
        raise ValueError("no past signals with enough history to check")
    rows, gap = table(pairs)
    base = 100 * sum(hit for _, hit in pairs) / len(pairs)
    said = 100 * sum(p for p, _ in pairs) / len(pairs)
    error = float(np.mean([(p - hit) ** 2 for p, hit in pairs]))
    plain = float(np.mean([(base / 100 - hit) ** 2 for _, hit in pairs]))
    good = gap < 10 and error < plain
    return [f"Calibration of the chance of reaching the target, {len(pairs)} past signals since {start.year}.", *rows, "",
            f"On average it said {said:.0f}% and {base:.0f}% happened. Average gap {gap:.1f} points (goal: under 10).",
            f"Error score {error:.4f}, against {plain:.4f} for always guessing {base:.0f}% (lower is better).",
            "Verdict: " + ("the chances are reasonably calibrated." if good else
                           "POORLY calibrated; do not rely on the chances." if gap >= 10 else
                           "close on average, but no better than always guessing the same number: they cannot tell "
                           "good ideas from bad ones."),
            "Days are limited to those known at each signal. Delisted companies are missing."]
