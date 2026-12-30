"""Price indicators in plain Python, so every step can be checked by hand.

Lists run oldest to newest. A function returns None when there is not enough history.
"""


def sma(values, n):
    return sum(values[-n:]) / n if len(values) >= n else None


def ema_series(values, n):
    """Seeded with the simple average of the first n values."""
    if len(values) < n:
        return []
    out, k = [sum(values[:n]) / n], 2 / (n + 1)
    for value in values[n:]:
        out.append(value * k + out[-1] * (1 - k))
    return out


def ema(values, n):
    series = ema_series(values, n)
    return series[-1] if series else None


def wilder(values, n):
    """Average of the first n values, then (previous * (n - 1) + new) / n."""
    if len(values) < n:
        return []
    out = [sum(values[:n]) / n]
    for value in values[n:]:
        out.append((out[-1] * (n - 1) + value) / n)
    return out


def rsi(closes, n=14):
    moves = [b - a for a, b in zip(closes, closes[1:])]
    up, down = wilder([max(m, 0) for m in moves], n), wilder([max(-m, 0) for m in moves], n)
    if not up:
        return None
    return 100.0 if down[-1] == 0 else 100 - 100 / (1 + up[-1] / down[-1])


def macd(closes, fast=12, slow=26, signal=9):
    if len(closes) < slow + signal - 1:
        return None
    quick, steady = ema_series(closes, fast), ema_series(closes, slow)
    line = [a - b for a, b in zip(quick[slow - fast:], steady)]
    average = ema_series(line, signal)[-1]
    return {"macd": line[-1], "signal": average, "histogram": line[-1] - average}


def true_ranges(highs, lows, closes):
    return [max(h - l, abs(h - p), abs(l - p)) for h, l, p in zip(highs[1:], lows[1:], closes)]


def atr(highs, lows, closes, n=14):
    series = wilder(true_ranges(highs, lows, closes), n)
    return series[-1] if series else None


def adx(highs, lows, closes, n=14):
    if len(closes) < 2 * n:
        return None
    plus, minus = [], []
    for i in range(1, len(closes)):
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        plus.append(up if up > down and up > 0 else 0)
        minus.append(down if down > up and down > 0 else 0)
    ranges, p, m = wilder(true_ranges(highs, lows, closes), n), wilder(plus, n), wilder(minus, n)
    plus_di = [100 * a / t if t else 0 for a, t in zip(p, ranges)]
    minus_di = [100 * a / t if t else 0 for a, t in zip(m, ranges)]
    dx = [100 * abs(a - b) / (a + b) if a + b else 0 for a, b in zip(plus_di, minus_di)]
    return {"adx": wilder(dx, n)[-1], "plus_di": plus_di[-1], "minus_di": minus_di[-1]}


def percentile(previous, value, window=252, minimum=None):
    """Share of the previous `window` readings below value (ties count half), times 100."""
    past = previous[-window:]
    if value is None or len(past) < (minimum or window):
        return None
    return 100 * (sum(p < value for p in past) + 0.5 * sum(p == value for p in past)) / len(past)


def relative_volume(volumes, n=20):
    if len(volumes) <= n:
        return None
    usual = sum(volumes[-n - 1:-1]) / n
    return volumes[-1] / usual if usual else None


def up_day_share(closes, volumes, n=20):
    """Share of the last n days' volume traded on days that closed higher."""
    if len(closes) <= n:
        return None
    total = sum(volumes[-n:])
    return sum(v for v, a, b in zip(volumes[-n:], closes[-n - 1:-1], closes[-n:]) if b > a) / total if total else None


def change(values, sessions):
    """Percent change over the last `sessions` sessions."""
    if len(values) <= sessions or not values[-sessions - 1]:
        return None
    return 100 * (values[-1] / values[-sessions - 1] - 1)


# The same indicators for every day at once (used by the backtest). Position i of each result
# uses only values 0..i, and equals the single-value function applied to values[: i + 1].

def padded(series: list, length: int) -> list:
    return [None] * (length - len(series)) + series


def sma_all(values, n):
    out, total = [None] * len(values), 0.0
    for i, value in enumerate(values):
        total += value
        if i >= n:
            total -= values[i - n]
        if i >= n - 1:
            out[i] = total / n
    return out


def rsi_all(closes, n=14):
    moves = [b - a for a, b in zip(closes, closes[1:])]
    up, down = wilder([max(m, 0) for m in moves], n), wilder([max(-m, 0) for m in moves], n)
    return padded([100.0 if d == 0 else 100 - 100 / (1 + u / d) for u, d in zip(up, down)], len(closes))


def atr_all(highs, lows, closes, n=14):
    return padded(wilder(true_ranges(highs, lows, closes), n), len(closes))


def macd_histogram_all(closes, fast=12, slow=26, signal=9):
    if len(closes) < slow + signal - 1:
        return [None] * len(closes)
    quick, steady = ema_series(closes, fast), ema_series(closes, slow)
    line = [a - b for a, b in zip(quick[slow - fast:], steady)]
    return padded([a - b for a, b in zip(line[signal - 1:], ema_series(line, signal))], len(closes))


def adx_all(highs, lows, closes, n=14):
    """(adx, plus_di, minus_di) for every day."""
    empty = [None] * len(closes)
    if len(closes) < 2 * n:
        return empty, empty, empty
    plus, minus = [], []
    for i in range(1, len(closes)):
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        plus.append(up if up > down and up > 0 else 0)
        minus.append(down if down > up and down > 0 else 0)
    ranges, p, m = wilder(true_ranges(highs, lows, closes), n), wilder(plus, n), wilder(minus, n)
    plus_di = [100 * a / t if t else 0 for a, t in zip(p, ranges)]
    minus_di = [100 * a / t if t else 0 for a, t in zip(m, ranges)]
    dx = [100 * abs(a - b) / (a + b) if a + b else 0 for a, b in zip(plus_di, minus_di)]
    size = len(closes)
    return padded(wilder(dx, n), size), padded(plus_di, size), padded(minus_di, size)
