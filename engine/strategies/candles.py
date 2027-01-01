"""Candlestick signals: the shape of the last one to three finished candles.

Shown as information only. No entry, stop or order uses them, and they are not tested on past prices.
"""

RECENT = 3       # signals from this many of the latest candles are listed


def _parts(o, h, l, c):
    body, size = abs(c - o), h - l
    return body, size, h - max(o, c), min(o, c) - l


def at(i: int, o: list, h: list, l: list, c: list, usual: float) -> list[tuple[str, str]]:
    """(name, side) for the candle at i, with the three before it. side: up, down or neutral."""
    body, size, upper, lower = _parts(o[i], h[i], l[i], c[i])
    if i < 7 or size <= 0:
        return []
    out = []
    green, pgreen = c[i] > o[i], c[i - 1] > o[i - 1]
    pbody, psize = abs(c[i - 1] - o[i - 1]), h[i - 1] - l[i - 1]
    # the move before the signal, measured up to the candle before it starts
    falling, rising = c[i - 1] < c[i - 6], c[i - 1] > c[i - 6]
    big = size >= 0.5 * usual
    if body <= 0.1 * size:
        out.append(("doji", "neutral"))
    elif big and lower >= 2 * body and upper <= 0.25 * size:
        if falling:
            out.append(("hammer", "up"))
        elif rising:
            out.append(("hanging man", "down"))
    elif big and upper >= 2 * body and lower <= 0.25 * size:
        if rising:
            out.append(("shooting star", "down"))
        elif falling:
            out.append(("inverted hammer", "up"))
    if big and body >= 0.9 * size:
        out.append(("bullish marubozu", "up") if green else ("bearish marubozu", "down"))
    top, bottom = max(o[i], c[i]), min(o[i], c[i])
    ptop, pbottom = max(o[i - 1], c[i - 1]), min(o[i - 1], c[i - 1])
    if big and body > pbody and green != pgreen and top >= ptop and bottom <= pbottom:
        if green and falling:
            out.append(("bullish engulfing", "up"))
        elif not green and rising:
            out.append(("bearish engulfing", "down"))
    long_before = psize >= usual and pbody >= 0.6 * psize
    if long_before and green != pgreen and body <= 0.5 * pbody and top < ptop and bottom > pbottom:
        if green and c[i - 2] > c[i - 1]:
            out.append(("bullish harami", "up"))
        elif not green and c[i - 2] < c[i - 1]:
            out.append(("bearish harami", "down"))
    middle = (o[i - 1] + c[i - 1]) / 2
    if long_before and green and not pgreen and o[i] < c[i - 1] and middle < c[i] < o[i - 1] and c[i - 2] > c[i - 1]:
        out.append(("piercing line", "up"))
    if long_before and not green and pgreen and o[i] > c[i - 1] and o[i - 1] < c[i] < middle and c[i - 2] < c[i - 1]:
        out.append(("dark cloud cover", "down"))
    first = abs(c[i - 2] - o[i - 2])
    if first >= 0.6 * (h[i - 2] - l[i - 2]) >= 0.3 * usual and pbody <= 0.3 * first and body >= 0.5 * first:
        half = (o[i - 2] + c[i - 2]) / 2
        if c[i - 2] < o[i - 2] and green and c[i] > half and c[i - 3] > c[i - 2]:
            out.append(("morning star", "up"))
        elif c[i - 2] > o[i - 2] and not green and c[i] < half and c[i - 3] < c[i - 2]:
            out.append(("evening star", "down"))
    three = range(i - 2, i + 1)
    if all(h[k] - l[k] >= 0.5 * usual and abs(c[k] - o[k]) >= 0.6 * (h[k] - l[k]) for k in three):
        if all(c[k] > o[k] and c[k] > c[k - 1] for k in three):
            out.append(("three white soldiers", "up"))
        elif all(c[k] < o[k] and c[k] < c[k - 1] for k in three):
            out.append(("three black crows", "down"))
    return out


def read(times: list, o: list, h: list, l: list, c: list, usual: float) -> list[dict]:
    """The latest sighting of each signal among the last few candles, newest first."""
    out, seen = [], set()
    for i in range(len(c) - 1, max(len(c) - 1 - RECENT, -1), -1):
        for name, side in at(i, o, h, l, c, usual):
            if name not in seen:
                seen.add(name)
                out.append({"name": name, "side": side, "time": times[i]})
    return out
