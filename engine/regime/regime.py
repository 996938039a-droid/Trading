"""Market mood: panic, up, down or sideways, checked in that order (docs/PRD.md)."""


def classify(facts: dict, rules: dict) -> str | None:
    """`facts`: vix_percentile, nifty_change_5d, nifty, sma_50, sma_200, breadth_above_200. None if unknown."""
    if any(value is None for value in facts.values()):
        return None
    panic, up, down = rules["panic"], rules["up"], rules["down"]
    if facts["vix_percentile"] > panic["vix_percentile_above"] or facts["nifty_change_5d"] < -panic["nifty_fall_pct_over"]:
        return "panic"
    if (facts["nifty"] > facts["sma_200"] and facts["sma_50"] > facts["sma_200"]
            and facts["breadth_above_200"] > up["breadth_above_200dma_pct_over"]):
        return "up"
    if facts["nifty"] < facts["sma_200"] and facts["breadth_above_200"] < down["breadth_above_200dma_pct_under"]:
        return "down"
    return "sideways"
