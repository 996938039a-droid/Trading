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

    def add(name, level, under, height, points):
        if level > now > under and height >= c["min_height_atr"] * atr:
            out.append({"name": name, "level": level, "under": under, "height": height, "points": sorted(points)})

    def top_between(a, b):
        k = max(range(a + 1, b), key=high.__getitem__)
        return (k, high[k])

    def peak(a, b):
        return max(high[a + 1:b]) if b - a > 1 else 0

    def held(since, floor):
        return min(low[since:]) >= floor - same

    if len(bottoms) >= 2:
        (a, first), (b, second) = bottoms[-2:]
        if abs(first - second) <= same and held(b, second) and peak(a, b):
            neck = peak(a, b)
            add("double bottom", neck, min(first, second), neck - min(first, second), [(a, first), top_between(a, b), (b, second)])
    if len(bottoms) >= 3:
        (a, left), (b, head), (d, right) = bottoms[-3:]
        if head < min(left, right) - same and abs(left - right) <= 2 * same and held(d, right):
            neck = max(peak(a, b), peak(b, d))
            add("inverse head and shoulders", neck, right, neck - head,
                [(a, left), top_between(a, b), (b, head), top_between(b, d), (d, right)])
    if len(tops) >= 2 and len(bottoms) >= 2:
        (a, one), (b, two) = tops[-2:]
        (c1, lower), (c2, higher) = bottoms[-2:]
        top, floor = max(one, two), min(lower, higher)
        if abs(one - two) <= same and max(high[b:]) <= top + same / 2:
            if higher > lower + same:
                add("ascending triangle", top, higher, top - lower, [(a, one), (b, two), (c1, lower), (c2, higher)])
            elif abs(lower - higher) <= same and held(c2, floor):
                add("rectangle (range)", top, floor, top - floor, [(a, one), (b, two), (c1, lower), (c2, higher)])
    if tops:
        k, top = tops[-1]
        since = n - 1 - k
        if c["flag_candles"][0] <= since <= c["flag_candles"][1] and max(high[k + 1:]) <= top:
            start = max(0, k - c["pole_candles"])
            foot = min(low[start:k + 1])
            pole, dip = top - foot, min(low[k + 1:])
            if pole >= c["pole_atr"] * atr and top - dip <= c["flag_retrace_at_most"] * pole:
                add("bull flag", top, dip, pole, [(low.index(foot, start), foot), (k, top), (low.index(dip, k + 1), dip)])
    if len(tops) >= 2:
        (a, left), (b, right) = tops[-2:]
        if b - a >= c["cup_candles"] and abs(left - right) <= 2 * same and n - 1 - b >= c["flag_candles"][0]:
            depth = right - min(low[a:b + 1])
            dip = min(low[b + 1:])
            if depth >= c["cup_depth_atr"] * atr and right - dip <= depth / 2 and max(high[b + 1:]) <= right:
                bowl = min(range(a, b + 1), key=low.__getitem__)
                add("cup and handle", right, dip, depth, [(a, left), (bowl, low[bowl]), (b, right), (low.index(dip, b + 1), dip)])
    return sorted(out, key=lambda s: s["level"])


def more(high: list, low: list, close: list, atr: float, p: int, c: dict) -> list[dict]:
    """Further patterns that are only shown. No entry uses them, so the tested rules stay as they were."""
    n = len(close)
    if not atr or n < 4 * p + 4:
        return []
    tops, bottoms = swings(high, low, p, n - c["lookback_candles"])
    same = c["same_level_atr"] * atr
    now, out = close[-1], []

    def add(name, level, under, height, points):
        if level > now > under and height >= c["min_height_atr"] * atr:
            out.append({"name": name, "level": level, "under": under, "height": height, "points": sorted(points)})

    if len(bottoms) >= 3:
        three = bottoms[-3:]
        lows_ = [v for _, v in three]
        if max(lows_) - min(lows_) <= 1.5 * same and min(low[three[-1][0]:]) >= min(lows_) - same:
            neck = max(high[three[0][0]:three[-1][0] + 1])
            add("triple bottom", neck, min(lows_), neck - min(lows_), three)
    if len(tops) >= 2 and len(bottoms) >= 2:
        (a, one), (b, two) = tops[-2:]
        (c1, first), (c2, second) = bottoms[-2:]
        points = [(a, one), (b, two), (c1, first), (c2, second)]
        if max(high[b:]) <= two and min(low[c2:]) >= second:
            if two < one - same and second > first + same:
                add("symmetrical triangle", two, second, one - first, points)
            elif two < one - same and second < first - same and one - two > first - second + same:
                add("falling wedge", two, second, one - second, points)
    if tops:
        k, top = tops[-1]
        since = n - 1 - k
        if c["flag_candles"][0] + 1 <= since <= c["flag_candles"][1] and max(high[k + 1:]) <= top:
            start = max(0, k - c["pole_candles"])
            foot = min(low[start:k + 1])
            pole, mid = top - foot, k + 1 + since // 2
            early_high, late_high = max(high[k + 1:mid]), max(high[mid:])
            early_low, late_low = min(low[k + 1:mid]), min(low[mid:])
            if (pole >= c["pole_atr"] * atr and top - early_low <= c["flag_retrace_at_most"] * pole
                    and late_high < early_high - same / 2 and late_low > early_low + same / 2):
                add("bull pennant", early_high, early_low, pole, [(low.index(foot, start), foot), (k, top)])
    return out


# the same shapes upside down
MIRROR = {"double bottom": "double top", "inverse head and shoulders": "head and shoulders",
          "ascending triangle": "descending triangle", "bull flag": "bear flag", "cup and handle": "inverted cup and handle",
          "triple bottom": "triple top", "falling wedge": "rising wedge", "bull pennant": "bear pennant"}
RECENT = 3       # a breakout this many candles ago is still "happening"


def read(times: list, high: list, low: list, close: list, atr: float, p: int, c: dict) -> list[dict]:
    """What can be seen on a chart: patterns forming or just broken out, upward and downward.

    Upward ones carry a buy entry, stop and target. Downward ones are warnings: the price under
    which they confirm, and where they point to.
    """
    out, seen = [], set()
    for sign in (1, -1):
        h, l, cl = (high, low, close) if sign == 1 else ([-v for v in low], [-v for v in high], [-v for v in close])
        for ago in range(RECENT + 1):
            end = len(cl) - ago
            shown = find(h[:end], l[:end], cl[:end], atr, p, c) + more(h[:end], l[:end], cl[:end], atr, p, c)
            for f in shown:
                broke = cl[-1] > f["level"]
                name = f["name"] if sign == 1 else MIRROR.get(f["name"])
                if not name or name in seen or (ago and not broke):
                    continue
                spots = [k for k, _ in f["points"]]
                if (f["height"] < c.get("clear_height_atr", 0) * atr
                        or max(spots) - min(spots) < c.get("clear_span_pivots", 0) * p + 2):
                    continue          # too slight to see on the chart
                seen.add(name)
                level = sign * f["level"]
                out.append({"name": name, "side": "up" if sign == 1 else "down",
                            "status": ("broke out" if sign == 1 else "broke down") if broke else "forming",
                            "level": level, "stop": sign * f["under"], "target": level + sign * f["height"],
                            "points": [[times[k], sign * v] for k, v in f["points"]]})
    return out


def usual_range(high: list, low: list, days: int = 14) -> float:
    pairs = list(zip(high[-days:], low[-days:]))
    return sum(h - l for h, l in pairs) / len(pairs) if pairs else 0.0


def weeks(rows: list, today) -> list[list]:
    """Finished weekly candles from daily rows [date, open, high, low, close, volume], oldest first."""
    out, last = [], None
    for day, open_, high, low, close, volume in rows:
        week = day.isocalendar()[:2]
        if week == today.isocalendar()[:2] and today.weekday() < 5:
            break                     # this week is still forming
        if week != last:
            out.append([day, open_, high, low, close, volume])
            last = week
        else:
            row = out[-1]
            row[2], row[3], row[4], row[5] = max(row[2], high), min(row[3], low), close, row[5] + volume
    return out
