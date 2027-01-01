"""Bands around the price, and levels above a rising stock where it may pause.

Both are shown on the stock pages and passed to the chat. Neither changes a trade.
"""

from math import floor

from . import levels, shapes

CANDLES, DEVIATIONS = 20, 2.0


def bands(closes: list, kind: str, pct: float = 3.0) -> tuple[float, float, float] | None:
    """(lower, middle, upper) from the last 20 closes."""
    recent = closes[-CANDLES:]
    if len(recent) < CANDLES:
        return None
    middle = sum(recent) / CANDLES
    half = (DEVIATIONS * (sum((c - middle) ** 2 for c in recent) / CANDLES) ** 0.5
            if kind == "bollinger" else middle * pct / 100)
    return middle - half, middle, middle + half


def band_signals(closes: list, config: dict) -> dict | None:
    """Where the last close sits against both bands, in words."""
    c = config["strategies"]["bands"]
    bollinger = bands(closes, "bollinger")
    envelope = bands(closes, "envelope", c["envelope_pct"])
    if not bollinger:
        return None
    now, found = closes[-1], []
    if now > envelope[2]:
        found.append({"name": "above the top envelope line", "tone": "down",
                      "tested": "On past prices, skipping swing buys here made +1.8% a year (2011-2018) and +2.5% "
                                "(2019-2026), against -10.0% and -3.0% without skipping. Both trailed the Nifty, and "
                                "this was the best of 8 ideas tried, so part of it may be luck."})
    if now > bollinger[2]:
        found.append({"name": "above the top Bollinger band", "tone": "down",
                      "tested": "On past prices, skipping swing buys here lost less (-4.4% and -0.4% a year against "
                                "-10.0% and -3.0%), but still lost."})
    for name, band in (("Bollinger band", bollinger), ("envelope line", envelope)):
        if now < band[0]:
            found.append({"name": f"below the bottom {name}", "tone": "flat",
                          "tested": "Often read as cheap. Only buying a fall to the middle line was tested, and that lost money."})
    look = c["squeeze_lookback"]
    if len(closes) >= look + CANDLES:
        widths = []
        for end in range(len(closes) - look + 1, len(closes) + 1):
            low, middle, high = bands(closes[:end], "bollinger")
            widths.append((high - low) / middle)
        if widths[-1] <= min(widths):
            found.append({"name": "Bollinger bands unusually narrow", "tone": "flat",
                          "tested": "Often said to come before a big move, either way. Not tested here."})
    return {"bollinger": list(bollinger), "envelope": list(envelope), "signals": found}


def run_size(high: list, low: list, close: list, i: int, atr: float, c: dict) -> float | None:
    """How far above its recent low a stock is, in daily ranges, if it counts as being on a run."""
    if i < max(c["run_low_days"], CANDLES) or not atr:
        return None
    risen = (close[i] - min(low[i - c["run_low_days"] + 1:i + 1])) / atr
    middle = sum(close[i - CANDLES + 1:i + 1]) / CANDLES
    return risen if risen >= c["run_atr"] and close[i] > middle else None


def round_step(price: float) -> float:
    return 10 if price < 200 else 50 if price < 1000 else 100 if price < 3000 else 500 if price < 10000 else 1000


def above(high: list, low: list, close: list, i: int, atr: float, config: dict) -> list[tuple[str, float]]:
    """Levels over today's close, from candles up to day i only."""
    c, level_rules = config["strategies"]["stall"], config["strategies"]["levels"]
    p, now = level_rules["pivot"], close[i]
    found = []
    peaks = [high[k] for k in levels.pivots(high, p, i - c["peak_lookback"], i, max) if high[k] > now]
    if peaks:
        found.append(("earlier peak", min(peaks)))
    year = max(high[max(0, i - 251):i + 1])
    if year > now:
        found.append(("52-week high", year))
    step = round_step(now)
    found.append(("round number", (floor(now / step) + 1) * step))
    recent = close[max(0, i + 1 - CANDLES):i + 1]
    for name, band in (("top Bollinger band", bands(recent, "bollinger")),
                       ("top envelope line", bands(recent, "envelope", config["strategies"]["bands"]["envelope_pct"]))):
        if band and band[2] > now:
            found.append((name, band[2]))
    start = max(0, i + 1 - level_rules["shapes"]["lookback_candles"])
    seen = shapes.read(list(range(start, i + 1)), high[start:i + 1], low[start:i + 1], close[start:i + 1], atr, p,
                       level_rules["shapes"])           # only read() reports patterns already broken out
    if targets := [f["target"] for f in seen if f["status"] == "broke out" and f["target"] > now]:
        found.append(("pattern target", min(targets)))
    return sorted(((kind, price) for kind, price in found if price - now <= c["within_atr"] * atr), key=lambda x: x[1])
