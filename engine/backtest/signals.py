"""For every past day, which stocks the swing rules would have picked, using only that day and earlier.

Data published later never enters: values at day t use rows 0..t, and the stock pool for a
month is ranked from sessions before the month began.
"""

from bisect import bisect_left, bisect_right
from datetime import timedelta

from engine.features import indicators as ind
from engine.features import layers as ly
from engine.regime import regime
from engine.screeners.screen import swing_rules


def series(bars: dict) -> dict:
    """Indicator values for each of one stock's days."""
    close, high, low, volume = bars["close"], bars["high"], bars["low"], bars["volume"]
    adx, plus_di, minus_di = ind.adx_all(high, low, close)
    return {
        "ema_20": ind.padded(ind.ema_series(close, 20), len(close)), "sma_50": ind.sma_all(close, 50),
        "sma_200": ind.sma_all(close, 200), "rsi": ind.rsi_all(close), "atr": ind.atr_all(high, low, close),
        "macd_histogram": ind.macd_histogram_all(close), "adx": adx, "plus_di": plus_di, "minus_di": minus_di,
        "index": {day: i for i, day in enumerate(bars["date"])},
    }


def monthly_pools(data: dict, days: list, size: int, minimum: int) -> dict:
    """{(year, month): the `size` most traded stocks over the 126 sessions before that month}."""
    pools = {}
    for day in days:
        month = (day.year, day.month)
        if month in pools:
            continue
        ranked = []
        for symbol, b in data.items():
            end = bisect_left(b["date"], day)          # strictly before this session
            start = max(0, end - 126)
            if end - start < minimum or (day - b["date"][end - 1]).days > 30:
                continue
            values = sorted(c * v for c, v in zip(b["close"][start:end], b["volume"][start:end]))
            ranked.append((values[len(values) // 2], symbol))
        pools[month] = [symbol for _, symbol in sorted(ranked, reverse=True)[:size]]
    return pools


class World:
    """Global layer score as it stood each morning after a session."""

    def __init__(self, rows: dict, rules: dict, window: int):
        """`rows`: {series: [(known_date, value)]} where known_date is when the value could be used."""
        self.rules, self.window, self.prepared = rules, window, {}
        for name, found in rows.items():
            dates, values = [d for d, _ in found], [v for _, v in found]
            if name not in rules["inverted_level"]:
                span = rules["index_return_sessions"] if name in rules["indices"] else rules["change_sessions"]
                values = [100 * (b / a - 1) if a else 0 for a, b in zip(values, values[span:])]
                dates = dates[span:]
            self.prepared[name] = (dates, values)

    def score(self, decision_day) -> float | None:
        found = {}
        for name, (dates, values) in self.prepared.items():
            end = bisect_right(dates, decision_day)
            if end and (decision_day - dates[end - 1]).days <= self.rules["stale_after_days"]:
                found[name] = ind.percentile(values[max(0, end - 1 - self.window):end - 1], values[end - 1], self.window)
        return ly.global_layer(found, self.rules).score


def candidates(data: dict, benchmark: dict, vix: dict, world_rows: dict, config: dict, start, end=None):
    """Return ({day: [picks]}, {day: regime}, pools). A pick has symbol, score, strength, atr, close."""
    rules, layer_rules = config["rules"], config["rules"]["layers"]
    swing, window = rules["desks"]["swing"], rules["signals"]["percentile_window_sessions"]
    high_days = swing["breakout"]["high_days"]
    all_days = [d for d in benchmark["date"] if end is None or d <= end]
    days = [d for d in all_days if d >= start]
    # breadth needs a year of its own past, so pools start that far back, each ranked from before its month
    first = max(0, all_days.index(days[0]) - window - 20) if days else 0
    pools = monthly_pools(data, all_days[first:], config["universe"]["pools"]["swing"],
                          config["universe"]["min_sessions_to_rank"])
    members = {s for chosen in pools.values() for s in chosen}
    computed = {s: series(data[s]) for s in members}
    world = World(world_rows, layer_rules["global"], window)
    nifty = series(benchmark)
    vix_index = {day: i for i, day in enumerate(vix["date"])}

    # breadth for every session, on the pool of that month
    above_long, above_short, advance, high_low = {}, {}, [], []
    for day in all_days[first:]:
        pool = pools[(day.year, day.month)]
        up = down = new_high = new_low = short = long_ = short_of = long_of = 0
        for symbol in pool:
            s, b = computed.get(symbol), data.get(symbol)
            i = s["index"].get(day) if s else None
            if i is None or i == 0:
                continue
            close = b["close"][i]
            up, down = up + (close > b["close"][i - 1]), down + (close < b["close"][i - 1])
            if s["sma_50"][i] is not None:
                short, short_of = short + (close > s["sma_50"][i]), short_of + 1
            if s["sma_200"][i] is not None:
                long_, long_of = long_ + (close > s["sma_200"][i]), long_of + 1
            if i >= window:
                past = b["close"][i - window:i]
                new_high, new_low = new_high + (close > max(past)), new_low + (close < min(past))
        above_short[day] = 100 * short / short_of if short_of else None
        above_long[day] = 100 * long_ / long_of if long_of else None
        advance.append((day, up, down))
        high_low.append((day, new_high - new_low))
    span = layer_rules["breadth"]["advance_decline_days"]
    ratio_days, ratios = [], []
    for i in range(span, len(advance) + 1):
        up, down = sum(a[1] for a in advance[i - span:i]), sum(a[2] for a in advance[i - span:i])
        ratio_days.append(advance[i - 1][0])
        ratios.append(up / (up + down) if up + down else 0.5)
    ratio_index = {day: i for i, day in enumerate(ratio_days)}
    hl_index = {day: i for i, (day, _) in enumerate(high_low)}
    hl_values = [v for _, v in high_low]

    def breadth_score(day):
        a, h = ratio_index.get(day), hl_index.get(day)
        ad = None if a is None else ind.percentile(ratios[max(0, a - window):a], ratios[a], window)
        nh = None if h is None else ind.percentile(hl_values[max(0, h - window):h], hl_values[h], window)
        return ly.breadth(above_short.get(day), above_long.get(day), ad, nh).score

    picks, moods = {}, {}
    weights = {name: row["swing"] for name, row in rules["weights_pct"].items()
               if name in config["backtest"]["score_layers"]}
    for day in days:
        n, v = nifty["index"].get(day), vix_index.get(day)
        closes = benchmark["close"]
        moods[day] = regime.classify({
            "vix_percentile": None if v is None else ind.percentile(vix["close"][max(0, v - window):v], vix["close"][v], window),
            "nifty_change_5d": None if n < 5 else 100 * (closes[n] / closes[n - 5] - 1),
            "nifty": closes[n], "sma_50": nifty["sma_50"][n], "sma_200": nifty["sma_200"][n],
            "breadth_above_200": above_long.get(day),
        }, rules["regime"])
        if moods[day] in (None, "panic"):
            continue
        pool = pools[(day.year, day.month)]
        here = {s: computed[s]["index"][day] for s in pool if day in computed[s]["index"]}
        returns = {s: 100 * (data[s]["close"][i] / data[s]["close"][i - 63] - 1) for s, i in here.items() if i >= 63}
        ordered = sorted(returns.values())
        shared = None
        for symbol, i in here.items():
            s, b = computed[symbol], data[symbol]
            if i < 200 or symbol not in returns or len(ordered) < 2:
                continue
            close = b["close"][i]
            if not close > s["sma_50"][i] > s["sma_200"][i]:
                continue  # cheap first test; swing_rules checks it again
            own = returns[symbol]
            strength = 100 * bisect_left(ordered, own) / (len(ordered) - 1)
            values = sorted(c * q for c, q in zip(b["close"][max(0, i - 125):i + 1], b["volume"][max(0, i - 125):i + 1]))
            middle = len(values) // 2
            x = {"median_value": values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2,
                 "close": close, "low": b["low"][i], "volume": b["volume"][i], "ema_20": s["ema_20"][i],
                 "sma_50": s["sma_50"][i], "sma_200": s["sma_200"][i], "strength_percentile": strength,
                 "prior_high": max(b["high"][i - high_days:i]),
                 "prior_volume": sum(b["volume"][i - high_days:i]) / high_days}
            if swing_rules(x, swing)[1]:
                continue
            if shared is None:
                shared = {"global": ly.Layer(world.score(day + timedelta(days=1))), "breadth": ly.Layer(breadth_score(day))}
            chart = ly.chart({k: x[k] for k in ("close", "ema_20", "sma_50", "sma_200", "strength_percentile")}
                             | {k: s[k][i] for k in ("rsi", "macd_histogram", "adx", "plus_di", "minus_di")},
                             layer_rules["chart"])
            usual = sum(b["volume"][i - 20:i]) / 20
            up_share = ind.up_day_share(b["close"][i - 20:i + 1], b["volume"][i - 20:i + 1])
            volume = ly.volume(b["volume"][i] / usual if usual else None, None, up_share, layer_rules["volume"])
            score, _ = ly.total(shared | {"chart": chart, "volume": volume}, weights)
            picks.setdefault(day, []).append({"symbol": symbol, "score": score, "strength": strength,
                                              "atr": s["atr"][i], "close": close, "median_value": x["median_value"],
                                              "kind": "breakout" if x["close"] > x["prior_high"] and
                                              x["volume"] >= swing["breakout"]["volume_multiple"] * x["prior_volume"] else "pullback"})
    for chosen in picks.values():
        chosen.sort(key=lambda p: (-(p["score"] or 0), -p["strength"], p["symbol"]))
    return picks, moods, pools
