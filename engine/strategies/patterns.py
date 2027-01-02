"""The chart patterns in docs/STRATEGIES.md, as rules on candles that have already closed.

Every function reads index i and earlier only. A setup gives a stop and maybe a target;
orders are filled at a later open.
"""

from engine.features import indicators as ind


class Stock:
    """One stock's daily candles with the averages the patterns use, and its weeks."""

    def __init__(self, bars: dict):
        self.date, self.open, self.high = bars["date"], bars["open"], bars["high"]
        self.low, self.close, self.volume = bars["low"], bars["close"], bars["volume"]
        n = len(self.close)
        self.ema20 = ind.padded(ind.ema_series(self.close, 20), n)
        self.sma50, self.sma150, self.sma200 = (ind.sma_all(self.close, k) for k in (50, 150, 200))
        self.index = {d: i for i, d in enumerate(self.date)}
        # weeks: [first daily index, last daily index, open, high, low, close, volume]
        self.weeks, self.week_of, key = [], [], None
        for i, d in enumerate(self.date):
            if d.isocalendar()[:2] != key:
                key = d.isocalendar()[:2]
                self.weeks.append([i, i, self.open[i], self.high[i], self.low[i], self.close[i], self.volume[i]])
            else:
                w = self.weeks[-1]
                w[1], w[3], w[4], w[5] = i, max(w[3], self.high[i]), min(w[4], self.low[i]), self.close[i]
                w[6] += self.volume[i]
            self.week_of.append(len(self.weeks) - 1)

    def finished_week(self, i: int) -> int | None:
        """On the first session of a week, the week that has just finished. Otherwise None."""
        w = self.week_of[i]
        return w - 1 if w and self.weeks[w][0] == i else None

    def week_average(self, w: int, n: int) -> float | None:
        return sum(x[5] for x in self.weeks[w - n + 1:w + 1]) / n if w >= n - 1 else None


def capped(close: float, stop: float, most_pct: float) -> float | None:
    """The stop, if it is below the price and no further than allowed."""
    return stop if close * (1 - most_pct / 100) <= stop < close else None


def vcp(s: Stock, i: int, c: dict, strength: float) -> dict | None:
    close, n = s.close[i], c["window"]
    if i < 252 or strength < c["strength_at_least"]:
        return None
    if not close > s.sma50[i] > s.sma150[i] > s.sma200[i] > s.sma200[i - c["rising_200_over"]]:
        return None
    if close < min(s.low[i - 251:i + 1]) * (1 + c["above_year_low_pct"] / 100):
        return None
    if close < max(s.high[i - 251:i + 1]) * (1 - c["below_year_high_pct"] / 100):
        return None
    if close <= max(s.high[i - n:i]) or s.volume[i] < c["breakout_volume"] * sum(s.volume[i - 50:i]) / 50:
        return None
    ranges = []
    for k in (2, 1, 0):   # three windows before today, oldest first
        a, b = i - (k + 1) * n, i - k * n
        ranges.append(100 * (max(s.high[a:b]) - min(s.low[a:b])) / max(s.high[a:b]))
    if not (ranges[0] > ranges[1] > ranges[2] and ranges[2] <= c["last_range_pct_at_most"]):
        return None
    if sum(s.volume[i - n:i]) / n >= sum(s.volume[i - 5 * n:i - n]) / (4 * n):
        return None
    stop = capped(close, min(s.low[i - n:i]), c["max_stop_pct"])
    return {"stop": stop, "target": None} if stop else None


def flag(s: Stock, i: int, c: dict, strength: float) -> dict | None:
    close = s.close[i]
    first, last = c["pullback_sessions"]
    if i < 200 or close <= s.sma50[i]:
        return None
    top = max(range(i - 14, i + 1), key=lambda k: s.high[k])
    if not first <= i - top <= last:
        return None
    start = max(0, top - c["impulse_sessions"])
    base = min(range(start, top + 1), key=lambda k: s.low[k])
    rise = s.high[top] - s.low[base]
    if base == top or rise < s.low[base] * c["impulse_pct_at_least"] / 100:
        return None
    low = min(s.low[top + 1:i + 1])
    if s.high[top] - low > c["retrace_at_most"] * rise or low > s.ema20[i] * (1 + c["near_ema_pct"] / 100):
        return None
    if sum(s.volume[top + 1:i]) / max(1, i - top - 1) >= sum(s.volume[base:top + 1]) / (top + 1 - base):
        return None
    o, h, body = s.open[i], s.high[i], abs(close - s.open[i])
    engulfing = close > o and s.close[i - 1] < s.open[i - 1] and close > s.open[i - 1]
    hammer = min(o, close) - s.low[i] >= 2 * body > 0 and close >= h - (h - s.low[i]) / 3
    if not (engulfing or hammer or close > s.high[i - 1]):
        return None
    stop = capped(close, low * 0.995, c["max_stop_pct"])
    return {"stop": stop, "target": close + c["target_r"] * (close - stop)} if stop else None


def double_bottom(s: Stock, i: int, c: dict, strength: float) -> dict | None:
    close, p = s.close[i], c["pivot"]
    if i < 200 or close <= s.sma200[i] or close <= s.close[i - 1]:
        return None
    if s.volume[i] < c["breakout_volume"] * sum(s.volume[i - 20:i]) / 20:
        return None
    lows = [k for k in range(i - c["lookback"], i - p + 1) if s.low[k] == min(s.low[k - p:k + p + 1])]
    for second in reversed(lows):
        for first in reversed(lows):
            apart = second - first
            if not c["apart"][0] <= apart <= c["apart"][1]:
                continue
            a, b = s.low[first], s.low[second]
            if abs(a / b - 1) > c["lows_within_pct"] / 100:
                continue
            neck = max(s.high[first:second + 1])
            if neck < max(a, b) * (1 + c["depth_pct_at_least"] / 100):
                continue
            # today must be the first close above the neckline, and the lows must still hold
            if not (s.close[i - 1] <= neck < close) or max(s.close[second:i]) > neck or min(s.low[second:i + 1]) < b:
                continue
            stop = max(b, close * (1 - c["max_stop_pct"] / 100))
            target = neck + (neck - min(a, b))
            if stop < close and target - close >= c["reward_r_at_least"] * (close - stop):
                return {"stop": stop, "target": target}
    return None


def stage2(s: Stock, i: int, c: dict, strength: float) -> dict | None:
    w, n, long_ = s.finished_week(i), c["base_weeks"], c["average_weeks"]
    if w is None or w < max(n, long_ + 4):
        return None
    week, base, average = s.weeks[w], s.weeks[w - n:w], s.week_average(w, long_)
    top, bottom = max(x[3] for x in base), min(x[4] for x in base)
    if (top - bottom) / top > c["base_depth_pct_at_most"] / 100 or not week[5] > top:
        return None
    if not (week[5] > average > s.week_average(w - 4, long_)):
        return None
    if week[6] < c["breakout_volume"] * sum(x[6] for x in s.weeks[w - 10:w]) / 10:
        return None
    close = s.close[i]
    stop = max(average * 0.97, close * (1 - c["max_stop_pct"] / 100))
    return {"stop": stop, "target": None} if stop < close else None


def pullback40(s: Stock, i: int, c: dict, strength: float) -> dict | None:
    w, long_ = s.finished_week(i), c["average_weeks"]
    if w is None or w < max(52, long_ + c["rising_over_weeks"]):
        return None
    week, average = s.weeks[w], s.week_average(w, long_)
    if not (week[5] > average > s.week_average(w - c["rising_over_weeks"], long_)):
        return None
    if week[4] > average * (1 + c["touch_pct"] / 100) or not (week[5] > week[2] and week[5] > s.weeks[w - 1][5]):
        return None
    if week[5] < s.weeks[w - 52][5] * (1 + c["year_gain_pct_at_least"] / 100):
        return None
    close = s.close[i]
    stop = max(average * 0.92, close * (1 - c["max_stop_pct"] / 100))
    return {"stop": stop, "target": None} if stop < close else None


def exit_signal(name: str, s: Stock, i: int, c: dict) -> str | None:
    """A rule-based exit decided on a close; the sale is at the next open."""
    if name == "vcp":
        return "closed under the 50-day average" if s.sma50[i] and s.close[i] < s.sma50[i] else None
    if name == "pb_ema":
        bottom = band_lines(s, c["average"])["bottom"][i]
        return "closed below the band" if bottom is not None and s.close[i] < bottom else None
    if name in ("stage2", "pullback40"):
        w = s.finished_week(i)
        average = None if w is None else s.week_average(w, c["average_weeks"])
        if average and s.weeks[w][5] < average * (1 - c.get("exit_below_pct", 0) / 100):
            return f"week closed under the {c['average_weeks']}-week average"
    return None


def band_lines(s: Stock, n: int) -> dict:
    """The EMA of highs (top), the EMA of closes (bottom) and the ATR, kept on the stock."""
    if not hasattr(s, "band"):
        s.band = {}
    if n not in s.band:
        pad = [None] * min(n - 1, len(s.close))
        s.band[n] = {"top": pad + ind.ema_series(s.high, n), "bottom": pad + ind.ema_series(s.close, n),
                     "atr": ind.atr_all(s.high, s.low, s.close)}
    return s.band[n]


def pb_ema(s: Stock, i: int, c: dict, strength: float = 0) -> dict | None:
    """A rising band between the 200-day EMAs is touched and the day closes back above it."""
    f = band_lines(s, c["average"])
    top, bottom = f["top"], f["bottom"]
    back = max(c["held_of"], c["rising_over"], c["earlier_touch_from"])
    if i < back or bottom[i - back] is None or not f["atr"][i]:
        return None
    if bottom[i] <= bottom[i - c["rising_over"]] or not (s.low[i] <= top[i] < s.close[i]):
        return None
    if sum(s.close[k] > top[k] for k in range(i - c["held_of"], i)) < c["held_at_least"]:
        return None
    if c["second_touch"] and not any(s.low[k] <= top[k]
                                     for k in range(i - c["earlier_touch_from"], i - c["earlier_touch_to"] + 1)):
        return None
    return {"stop": bottom[i] - c["stop_atr"] * f["atr"][i], "target": None}


SETUPS = {"vcp": vcp, "flag": flag, "double_bottom": double_bottom, "stage2": stage2, "pullback40": pullback40,
          "pb_ema": pb_ema}
