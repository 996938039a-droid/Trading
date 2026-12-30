"""The layer scores. Each returns a Layer that lists what went in and what was missing.

A part that is missing is dropped and the rest of the layer rescaled. A layer with no
parts is missing altogether; it is never filled with a neutral 50.
"""

from dataclasses import dataclass, field


@dataclass
class Layer:
    score: float | None
    inputs: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)


def missing(reason: str) -> Layer:
    return Layer(None, {}, [reason])


def weighted(parts: dict, weights: dict, inputs: dict | None = None) -> Layer:
    have = {k: v for k, v in parts.items() if v is not None}
    total = sum(weights[k] for k in have)
    lost = [k for k, v in parts.items() if v is None]
    if not total:
        return Layer(None, inputs or {}, lost)
    return Layer(sum(weights[k] * v for k, v in have.items()) / total, inputs or dict(have), lost)


def mean(parts: dict, inputs: dict | None = None) -> Layer:
    return weighted(parts, dict.fromkeys(parts, 1), inputs)


def global_layer(percentiles: dict, rules: dict) -> Layer:
    """`percentiles` holds P(x) for each world series; some count inverted."""
    inverted = rules["inverted_level"] + rules["inverted_change"]
    parts = {name: None if (p := percentiles.get(name)) is None else (100 - p if name in inverted else p)
             for name in rules["indices"] + inverted}
    return mean(parts)


def india_macro(changes: dict, rules: dict, sector_adjustment: float = 0) -> Layer:
    """`changes` maps an indicator to latest minus previous."""
    parts = {}
    for name, higher_good in rules["higher_is_better"].items():
        move = changes.get(name)
        if move is None:
            parts[name] = None
        elif move == 0:
            parts[name] = rules["unchanged"]
        else:
            parts[name] = rules["improving"] if (move > 0) == higher_good else rules["worsening"]
    layer = mean(parts)
    if layer.score is not None:
        layer.score = max(0, min(100, layer.score + sector_adjustment))
    return layer


def flows(percentiles: dict, rules: dict) -> Layer:
    names = ("fii_5d", "fii_20d", "dii_5d", "fii_futures_long")
    return weighted({k: percentiles.get(k) for k in names}, rules)


def breadth(above_short, above_long, advance_decline_pct, high_low_pct) -> Layer:
    return mean({"above_50_day_average_pct": above_short, "above_200_day_average_pct": above_long,
                 "advance_decline_percentile": advance_decline_pct, "new_highs_less_lows_percentile": high_low_pct})


def derivatives(price_change, oi_change, rules: dict) -> Layer:
    if price_change is None or oi_change is None:
        return missing("futures open interest")
    if oi_change >= 0:
        kind = "long_build_up" if price_change >= 0 else "short_build_up"
    else:
        kind = "short_covering" if price_change >= 0 else "long_unwinding"
    return Layer(rules[kind], {"price_change_pct": price_change, "open_interest_change_pct": oi_change, "kind": kind})


def sector_strength(returns: tuple, benchmark: tuple, rules: dict) -> float:
    """1, 3 and 6 month returns, each less the benchmark's."""
    weights = (rules["month_1"], rules["month_3"], rules["month_6"])
    return sum(w * (r - b) for w, r, b in zip(weights, returns, benchmark))


def rank_among(value: float, others: list[float]) -> float:
    """100 for the strongest, 0 for the weakest. `others` excludes the value itself."""
    return 100 * sum(o < value for o in others) / len(others)


def chart(facts: dict, rules: dict) -> Layer:
    """`facts` holds close, ema_20, sma_50, sma_200, strength_percentile, rsi, macd_histogram, adx, plus_di, minus_di."""
    absent = [k for k, v in facts.items() if v is None]
    if absent:
        return missing("price history for " + ", ".join(absent))
    low, high = rules["rsi_range"]
    hit = {
        "above_ema_20": facts["close"] > facts["ema_20"],
        "above_sma_50": facts["close"] > facts["sma_50"],
        "above_sma_200": facts["close"] > facts["sma_200"],
        "sma_50_above_200": facts["sma_50"] > facts["sma_200"],
        "rsi_in_range": low <= facts["rsi"] <= high,
        "macd_positive": facts["macd_histogram"] > 0,
        "strong_trend": facts["adx"] > rules["adx_over"] and facts["plus_di"] > facts["minus_di"],
    }
    score = sum(rules["points"][k] for k, yes in hit.items() if yes)
    return Layer(score + rules["strength_multiplier"] * facts["strength_percentile"], facts | {"passed": [k for k in hit if hit[k]]})


def volume(rel_volume, delivery_percentile, up_share, rules: dict) -> Layer:
    parts = {
        "relative_volume": None if rel_volume is None else 100 * min(rel_volume / rules["full_at_relative_volume"], 1),
        "delivery": delivery_percentile,
        "up_days": None if up_share is None else 100 * up_share,
    }
    return weighted(parts, rules, {"relative_volume": rel_volume, "delivery_percentile": delivery_percentile,
                                   "up_day_volume_share": up_share})


def fundamentals(percentiles: dict, weights: dict) -> Layer:
    """`percentiles` are sector percentiles of the raw figures. A negative weight means lower is better."""
    parts = {k: None if percentiles.get(k) is None else (100 - percentiles[k] if weights[k] < 0 else percentiles[k])
             for k in weights}
    return weighted(parts, {k: abs(w) for k, w in weights.items()})


def ownership(pledge_pct, promoter_change, institution_change, insider_net_qty, rules: dict) -> Layer:
    if pledge_pct is None or promoter_change is None or institution_change is None:
        return missing("shareholding for two quarters")

    def direction(move):
        return (move > 0) - (move < 0)

    score = (rules["start"] + (rules["any_pledge"] if pledge_pct > 0 else 0)
             + rules["promoter_change"] * direction(promoter_change)
             + rules["institution_change"] * direction(institution_change)
             + (rules["insider_buying"] if (insider_net_qty or 0) > 0 else 0))
    return Layer(score, {"pledge_pct": pledge_pct, "promoter_change": promoter_change,
                         "institution_change": institution_change, "insider_net_qty": insider_net_qty},
                 [] if insider_net_qty is not None else ["insider trades"])


def news(items: list[tuple], rules: dict) -> Layer:
    """`items` are (tone -2..2, importance 1..3, sessions old)."""
    total = sum(t * i * 0.5 ** (age / rules["half_life_sessions"]) for t, i, age in items)
    return Layer(max(0, min(100, rules["start"] + rules["step"] * total)), {"items": len(items)})


def total(layers: dict, weights: dict) -> tuple[float | None, float]:
    """Return (weighted mean of the layers present, percent of weight missing)."""
    have = {k: l.score for k, l in layers.items() if l.score is not None and weights[k]}
    present = sum(weights[k] for k in have)
    lost = 100 * (sum(weights.values()) - present) / sum(weights.values())
    return (sum(weights[k] * v for k, v in have.items()) / present if present else None), lost
