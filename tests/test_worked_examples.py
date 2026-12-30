"""The engine must reach the answers in docs/WORKED_EXAMPLES.md."""

import json
from pathlib import Path

import pytest

from engine import config
from engine.features import indicators as ind
from engine.features import layers as ly
from engine.regime import regime

EXAMPLES = {e["name"]: e["expected"] for e in
            json.loads((Path(__file__).parent / "fixtures/worked_examples.json").read_text(encoding="utf-8"))}
RULES = config.load()["rules"]
L = RULES["layers"]
CLOSES = [100 + 0.5 * i + [0, 1.2, -0.8, 0.6, -1.5][i % 5] for i in range(45)]
HIGHS, LOWS = [c + 1.5 for c in CLOSES], [c - 1.25 for c in CLOSES]


def near(value, name):
    assert value == pytest.approx(EXAMPLES[name], abs=1e-3), name


def test_indicators():
    near(ind.sma(CLOSES, 20), "Simple average, 20 days")
    near(ind.ema(CLOSES, 20), "EMA, 20 days")
    near(ind.rsi(CLOSES), "RSI(14)")
    near(ind.atr(HIGHS, LOWS, CLOSES), "ATR(14)")
    for name, got in (("MACD(12, 26, 9)", ind.macd(CLOSES)), ("ADX(14)", ind.adx(HIGHS, LOWS, CLOSES))):
        assert got == pytest.approx(EXAMPLES[name], abs=1e-3)


def test_percentile():
    past = list(range(1, 253))
    near(ind.percentile(past, 190), "Percentile P(x)")
    near(100 - ind.percentile(past, 190), "Inverted percentile")
    assert ind.percentile(past[:100], 50) is None


def test_layers():
    world = dict(zip(L["global"]["indices"] + L["global"]["inverted_level"] + L["global"]["inverted_change"],
                     [70, 60, 55, 65, 40, 60, 45, 70, 50]))
    near(ly.global_layer(world, L["global"]).score, "Global")
    moves = {"inflation": -1, "repo_rate": 0, "iip": -1, "pmi": 1, "gst": 1}
    near(ly.india_macro(moves, L["india_macro"], 10).score, "India macro")
    near(ly.flows(dict(fii_5d=80, fii_20d=60, dii_5d=50, fii_futures_long=40), L["flows"]).score, "Flows")
    near(ly.flows(dict(fii_5d=80, fii_20d=60, dii_5d=50), L["flows"]).score, "Flows with a missing part")
    near(ly.breadth(58, 62, 70, 66).score, "Breadth")
    near(ly.derivatives(1.2, -3, L["derivatives"]).score, "Derivatives")
    facts = dict(close=110, ema_20=105, sma_50=100, sma_200=90, strength_percentile=75, rsi=62,
                 macd_histogram=1, adx=22, plus_di=25, minus_di=15)
    near(ly.chart(facts, L["chart"]).score, "Chart")
    near(ly.volume(1.5, 70, 0.6, L["volume"]).score, "Volume")
    near(ly.volume(1.5, None, 0.6, L["volume"]).score, "Volume without delivery data")
    near(ly.fundamentals(dict(roce_pct=80, sales_growth_3y_pct=60, profit_growth_3y_pct=70, debt_to_equity=10,
                              cash_flow_to_profit=50, pe=60), L["fundamentals"]["company"]).score, "Fundamentals")
    near(ly.fundamentals(dict(roa_pct=80, gross_npa_pct=30, capital_adequacy_pct=60, loan_growth_pct=50, pb=60),
                         L["fundamentals"]["bank"]).score, "Fundamentals (banks)")
    near(ly.ownership(3, 1, -1, 500, L["ownership"]).score, "Ownership")
    near(ly.news([(2, 2, 2), (-1, 1, 0)], L["news"]).score, "News")


def test_sector_strength_and_rank():
    strength = ly.sector_strength((4, 10, 12), (2, 5, 9), L["sector"])
    assert strength == pytest.approx(EXAMPLES["Sector strength"]["strength"])
    others = [strength - 1] * 15 + [strength + 1] * 4
    assert ly.rank_among(strength, others) == pytest.approx(EXAMPLES["Sector strength"]["score"], abs=1e-3)


def test_totals():
    weights = {name: row["swing"] for name, row in RULES["weights_pct"].items()}
    scores = dict(zip(weights, [51.7, 68, 62, 64, 65, 78.9, 85, 69, 64.5, 45, 60]))
    layers = {k: ly.Layer(v) for k, v in scores.items()}
    near(ly.total(layers, weights)[0], "Swing total")
    layers["derivatives"] = ly.Layer(None)
    near(ly.total(layers, weights)[0], "Swing total, stock without futures")
    layers["chart"] = ly.Layer(None)
    assert ly.total(layers, weights)[1] == EXAMPLES["Too much missing"]["missing_weight"]


@pytest.mark.parametrize("name,facts", [
    ("Panic comes first", (93, 0, 110, 105, 100, 60)),
    ("Up", (40, 1, 110, 105, 100, 61)),
    ("Down", (70, -2, 90, 95, 100, 34)),
    ("Sideways", (50, 0, 110, 105, 100, 48)),
])
def test_regime(name, facts):
    keys = ("vix_percentile", "nifty_change_5d", "nifty", "sma_50", "sma_200", "breadth_above_200")
    assert regime.classify(dict(zip(keys, facts)), RULES["regime"]) == EXAMPLES[name]
