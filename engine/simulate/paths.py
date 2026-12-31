"""Thousands of possible next weeks, built from the stock's own past days, walked through the exit rules.

A day is kept whole (open, high, low, close against the previous close), and days are drawn
in blocks, so runs of good or bad days survive. Exits follow the same order as the backtest.
"""

from datetime import date

import numpy as np

from engine.backtest.costs import delivery


def ratios(bars: dict) -> tuple[np.ndarray, list[date]]:
    """[open, high, low, close] of each day divided by the previous close."""
    close = np.asarray(bars["close"], dtype=float)
    out = np.column_stack([np.asarray(bars[k], dtype=float)[1:] / close[:-1] for k in ("open", "high", "low", "close")])
    return out, bars["date"][1:]


def draw(history: np.ndarray, paths: int, days: int, block: int, rng) -> np.ndarray:
    """Block bootstrap: an array of paths x days x 4."""
    block = min(block, len(history))
    blocks = -(-days // block)
    starts = rng.integers(0, len(history) - block + 1, size=(paths, blocks))
    index = (starts[..., None] + np.arange(block)).reshape(paths, -1)[:, :days]
    return history[index]


def prices(steps: np.ndarray, start: float) -> np.ndarray:
    """Turn day ratios into price paths starting from the signal day's close."""
    closes = start * np.cumprod(steps[..., 3], axis=1)
    previous = np.concatenate([np.full((len(steps), 1), start), closes[:, :-1]], axis=1)
    return steps * previous[..., None]


def walk(bars: np.ndarray, close: float, atr: float, stop_atr: float, target_r: float, trail_atr: float,
         max_sessions: int, slip: float) -> dict:
    """Buy at the first open and apply the exits. `bars` is paths x days x [open, high, low, close]."""
    paths, days = len(bars), min(bars.shape[1], max_sessions)
    first_stop = close - stop_atr * atr
    entry = bars[:, 0, 0] * (1 + slip)
    alive = (bars[:, 0, 0] > first_stop) & (entry > first_stop)   # otherwise the order is cancelled
    taken = alive.copy()
    stop = np.full(paths, first_stop)
    target = entry + target_r * (entry - first_stop) if target_r else np.full(paths, np.inf)
    high_close, exit_price = entry.copy(), np.zeros(paths)
    why = np.full(paths, "", dtype="<U6")
    for day in range(days):
        o, h, low, c = (bars[:, day, k] for k in range(4))

        def leave(mask, price, reason):
            mask = mask & alive
            exit_price[mask], why[mask] = price[mask], reason
            alive[mask] = False

        if day:
            leave(o <= stop, o, "stop")
        leave(low <= stop, stop, "stop")
        if day:
            leave(o >= target, o, "target")
        leave(h >= target, target, "target")
        if day == days - 1:
            leave(alive.copy(), c, "time")
        high_close = np.maximum(high_close, c)
        if trail_atr:
            stop = np.maximum(stop, high_close - trail_atr * atr)
    return {"taken": taken, "entry": entry, "exit": exit_price * (1 - slip), "why": why}


def money(result: dict, qty: int, costs: dict) -> np.ndarray:
    """Profit or loss after charges, for the paths where the buy happened."""
    taken = result["taken"]
    bought, sold = qty * result["entry"][taken], qty * result["exit"][taken]
    return sold - bought - delivery(bought, "buy", costs)["total"] - delivery(sold, "sell", costs)["total"]


def summarise(result: dict, qty: int, costs: dict) -> dict:
    pnl = money(result, qty, costs)
    why = result["why"][result["taken"]]
    if not len(pnl):
        return {"p_target": 0.0, "p_stop": 0.0, "p_time": 0.0, "ev": 0.0, "cvar95": 0.0}
    worst = np.sort(pnl)[: max(1, len(pnl) // 20)]
    return {"p_target": float(np.mean(why == "target")), "p_stop": float(np.mean(why == "stop")),
            "p_time": float(np.mean(why == "time")), "ev": float(pnl.mean()), "cvar95": float(worst.mean())}
