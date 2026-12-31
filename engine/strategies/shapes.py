"""Chart patterns that give an entry, a stop and a target (D31).

The same definitions serve daily candles (swing) and 5-minute candles (intraday): sizes are
measured in the usual candle range (ATR), not in rupees. Only candles already finished are
passed in, and only patterns the price has not yet broken out of are returned.
"""


def swings(high: list, low: list, p: int, start: int) -> tuple[list, list]:
    """(index, price) of swing highs and lows: the extreme of p candles on each side."""
    tops = [(k, high[k]) for k in range(max(p, start), len(high) - p) if high[k] == max(high[k - p:k + p + 1])]
    bottoms = [(k, low[k]) for k in range(max(p, start), len(low) - p) if low[k] == min(low[k - p:k + p + 1])]
    # a flat stretch is one swing, not several
    clean = lambda found: [s for n, s in enumerate(found) if n == 0 or s[0] - found[n - 1][0] > p]
    return clean(tops), clean(bottoms)


def find(high: list, low: list, close: list, atr: float, p: int, c: dict) -> list[dict]:
    """Patterns waiting to break upwards: {name, level, under, height}, nearest level first."""
    n = len(close)
    if not atr or n < 4 * p + 4:
        return []
    tops, bottoms = swings(high, low, p, n - c["lookback_candles"])
    same = c["same_level_atr"] * atr
    now, out = close[-1], []

    def add(name, level, under, height):
        if level > now > under and height >= c["min_height_atr"] * atr:
            out.append({"name": name, "level": level, "under": under, "height": height})

    def peak(a, b):
        return max(high[a + 1:b]) if b - a > 1 else 0

    def held(since, floor):
        return min(low[since:]) >= floor - same

    if len(bottoms) >= 2:
        (a, first), (b, second) = bottoms[-2:]
        if abs(first - second) <= same and held(b, second) and peak(a, b):
            neck = peak(a, b)
            add("double bottom", neck, min(first, second), neck - min(first, second))
    if len(bottoms) >= 3:
        (a, left), (b, head), (d, right) = bottoms[-3:]
        if head < min(left, right) - same and abs(left - right) <= 2 * same and held(d, right):
            neck = max(peak(a, b), peak(b, d))
            add("inverse head and shoulders", neck, right, neck - head)
    if len(tops) >= 2 and len(bottoms) >= 2:
        (a, one), (b, two) = tops[-2:]
        (c1, lower), (c2, higher) = bottoms[-2:]
        top, floor = max(one, two), min(lower, higher)
        if abs(one - two) <= same and max(high[b:]) <= top + same / 2:
            if higher > lower + same:
                add("ascending triangle", top, higher, top - lower)
            elif abs(lower - higher) <= same and held(c2, floor):
                add("rectangle (range)", top, floor, top - floor)
    if tops:
        k, top = tops[-1]
        since = n - 1 - k
        if c["flag_candles"][0] <= since <= c["flag_candles"][1] and max(high[k + 1:]) <= top:
            start = max(0, k - c["pole_candles"])
            foot = min(low[start:k + 1])
            pole, dip = top - foot, min(low[k + 1:])
            if pole >= c["pole_atr"] * atr and top - dip <= c["flag_retrace_at_most"] * pole:
                add("bull flag", top, dip, pole)
    if len(tops) >= 2:
        (a, left), (b, right) = tops[-2:]
        if b - a >= c["cup_candles"] and abs(left - right) <= 2 * same and n - 1 - b >= c["flag_candles"][0]:
            depth = right - min(low[a:b + 1])
            dip = min(low[b + 1:])
            if depth >= c["cup_depth_atr"] * atr and right - dip <= depth / 2 and max(high[b + 1:]) <= right:
                add("cup and handle", right, dip, depth)
    return sorted(out, key=lambda s: s["level"])


def usual_range(high: list, low: list, days: int = 14) -> float:
    pairs = list(zip(high[-days:], low[-days:]))
    return sum(h - l for h, l in pairs) / len(pairs) if pairs else 0.0
