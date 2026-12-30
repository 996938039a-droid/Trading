"""Writes docs/WORKED_EXAMPLES.md and tests/fixtures/worked_examples.json.

Reference arithmetic only, in plain Python with made-up inputs. The engine must reach the
same answers with its own code. Run: python tools/worked_examples.py
"""

import json
from math import floor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
examples = []


def add(section, name, rule, inputs, expected, note=""):
    examples.append(dict(section=section, name=name, rule=rule, inputs=inputs, expected=expected, note=note))


def r(x, n=4):
    return round(x, n)


# ---------- indicators ----------
def sma(xs, n):
    return sum(xs[-n:]) / n


def ema_series(xs, n):
    """Seeded with the simple average of the first n values."""
    out, k = [sum(xs[:n]) / n], 2 / (n + 1)
    for x in xs[n:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


def wilder(xs, n):
    """Average of the first n values, then (previous * (n - 1) + new) / n."""
    out = [sum(xs[:n]) / n]
    for x in xs[n:]:
        out.append((out[-1] * (n - 1) + x) / n)
    return out


def rsi(closes, n=14):
    d = [b - a for a, b in zip(closes, closes[1:])]
    up, down = wilder([max(x, 0) for x in d], n)[-1], wilder([max(-x, 0) for x in d], n)[-1]
    return 100.0 if down == 0 else 100 - 100 / (1 + up / down)


def true_ranges(bars):
    return [max(h - l, abs(h - pc), abs(l - pc)) for (_, _, pc), (h, l, _) in zip(bars, bars[1:])]


def adx(bars, n=14):
    plus, minus = [], []
    for (h0, l0, _), (h1, l1, _) in zip(bars, bars[1:]):
        up, down = h1 - h0, l0 - l1
        plus.append(up if up > down and up > 0 else 0)
        minus.append(down if down > up and down > 0 else 0)
    atr, p, m = wilder(true_ranges(bars), n), wilder(plus, n), wilder(minus, n)
    pdi, mdi = [100 * a / t for a, t in zip(p, atr)], [100 * a / t for a, t in zip(m, atr)]
    dx = [100 * abs(a - b) / (a + b) if a + b else 0 for a, b in zip(pdi, mdi)]
    return wilder(dx, n)[-1], pdi[-1], mdi[-1]


closes = [100 + 0.5 * i + [0, 1.2, -0.8, 0.6, -1.5][i % 5] for i in range(45)]
bars = [(c + 1.5, c - 1.25, c) for c in closes]
series = "close[i] = 100 + 0.5i + [0, 1.2, -0.8, 0.6, -1.5][i mod 5], for i = 0..44"
add("Indicators", "Simple average, 20 days", "Mean of the last 20 closes", series, r(sma(closes, 20)))
add("Indicators", "EMA, 20 days", "k = 2/21, seeded with the first 20-day simple average", series, r(ema_series(closes, 20)[-1]))
add("Indicators", "RSI(14)", "Wilder smoothing", series, r(rsi(closes)))
fast, slow = ema_series(closes, 12), ema_series(closes, 26)
macd = [a - b for a, b in zip(fast[14:], slow)]
signal = ema_series(macd, 9)[-1]
add("Indicators", "MACD(12, 26, 9)", "EMA12 - EMA26, its 9-day EMA, and the difference", series,
    dict(macd=r(macd[-1]), signal=r(signal), histogram=r(macd[-1] - signal)))
hl = series + "; high = close + 1.5; low = close - 1.25"
add("Indicators", "ATR(14)", "Wilder average of the true range", hl, r(wilder(true_ranges(bars), 14)[-1]))
a, p, m = adx(bars)
add("Indicators", "ADX(14)", "Wilder directional movement", hl, dict(adx=r(a), plus_di=r(p), minus_di=r(m)))
ticks = [(101, 200), (102, 300), (100, 500)]
add("Indicators", "VWAP", "Sum of price x volume / sum of volume, from the day's open", "(price, volume): " + str(ticks),
    r(sum(p * v for p, v in ticks) / sum(v for _, v in ticks)))
add("Indicators", "Relative volume", "Today's volume / mean of the previous 20 days", "today 1,800,000; 20-day mean 1,200,000", 1.5)


# ---------- percentile ----------
def pct(history, x):
    return 100 * (sum(h < x for h in history) + 0.5 * sum(h == x for h in history)) / len(history)


add("Scoring", "Percentile P(x)", "100 x (values below x + half the ties) / count, over the previous 252 sessions, today excluded",
    "previous 252 values are 1, 2, ..., 252; today = 190", r(pct(range(1, 253), 190)))
add("Scoring", "Inverted percentile", "100 - P(x)", "same as above", r(100 - pct(range(1, 253), 190)))

# ---------- layers ----------
g = [70, 60, 55, 65, 100 - 40, 100 - 60, 100 - 45, 100 - 70, 100 - 50]
add("Layers", "Global", "Mean of nine parts, equal weight: P of four index returns, then inverted P of US VIX, US 10-year, dollar index, USD/INR, Brent",
    "P: 70, 60, 55, 65 and 40, 60, 45, 70, 50 (these five are inverted)", r(sum(g) / 9))
add("Layers", "India macro", "Improving 70, unchanged 50, worsening 30; mean of five; then sector adjustment of up to 10 either way",
    "inflation improving, repo unchanged, IIP worsening, PMI improving, GST improving; sector +10", (70 + 50 + 30 + 70 + 70) / 5 + 10)
add("Layers", "Flows", "0.4 P(FII 5d) + 0.2 P(FII 20d) + 0.2 P(DII 5d) + 0.2 P(FII index futures long share)", "80, 60, 50, 40",
    r(.4 * 80 + .2 * 60 + .2 * 50 + .2 * 40))
add("Layers", "Flows with a missing part", "Drop the part and rescale the rest of the layer", "80, 60, 50, missing", r((.4 * 80 + .2 * 60 + .2 * 50) / .8),
    "Proposed rule, see DECISIONS.md")
add("Layers", "Breadth", "Mean of % above 50-day, % above 200-day, P(10-day advance/decline), P(new highs - new lows)", "58, 62, 70, 66", r((58 + 62 + 70 + 66) / 4))
add("Layers", "Derivatives", "Price and open interest: up/up 80, up/down 65, down/down 35, down/up 20", "price +1.2%, open interest -3%", 65)
add("Layers", "Sector strength", "0.3 x 1-month + 0.4 x 3-month + 0.3 x 6-month return, each minus Nifty; then percentile among sectors",
    "sector 4%, 10%, 12%; Nifty 2%, 5%, 9%; strength is above 15 of the 19 other sectors", dict(strength=r(.3 * 2 + .4 * 5 + .3 * 3), score=r(100 * 15 / 19)))
add("Layers", "Chart", "Sum of points", "above 20 EMA, 50-day and 200-day; 50 above 200; 3-month strength percentile 75; RSI 62; MACD histogram positive; ADX 22",
    10 + 15 + 15 + 10 + 75 * .2 + 10 + 10 + 0)
add("Layers", "Volume", "40 x min(relative volume / 2, 1) + 0.3 x P(delivery %) + 30 x up-day share", "relative volume 1.5; P(delivery) 70; up-day share 0.6",
    r(40 * .75 + .3 * 70 + 30 * .6))
add("Layers", "Volume without delivery data", "Drop the delivery part and rescale by 100/70", "relative volume 1.5; up-day share 0.6", r((40 * .75 + 30 * .6) / .7),
    "Proposed rule, see DECISIONS.md")
add("Layers", "Fundamentals", "Points x sector percentile / 100", "ROCE 80, sales growth 60, profit growth 70, low debt 90, cash flow/profit 50, cheapness 40",
    r(.2 * 80 + .15 * 60 + .15 * 70 + .15 * 90 + .15 * 50 + .2 * 40))
add("Layers", "Fundamentals (banks)", "Points x sector percentile / 100", "return on assets 80, low bad loans 70, capital 60, loan growth 50, low price/book 40",
    r(.25 * 80 + .25 * 70 + .15 * 60 + .15 * 50 + .2 * 40))
add("Layers", "Ownership", "Start 50, then add or subtract", "pledge 3%; promoter holding up; institutions down; insider buying", 50 - 15 + 10 - 10 + 10)
add("Layers", "News", "50 + 10 x sum(tone x importance x 0.5^(sessions / 2)), limited to 0-100", "tone +2, importance 2, 2 sessions old; tone -1, importance 1, today",
    r(50 + 10 * (2 * 2 * .5 + -1)))

# ---------- total ----------
W = dict(global_=8, macro=5, flows=10, breadth=7, derivatives=5, sector=15, chart=20, volume=15, fundamentals=5, ownership=3, news=7)
S = dict(global_=51.7, macro=68, flows=62, breadth=64, derivatives=65, sector=78.9, chart=85, volume=69, fundamentals=64.5, ownership=45, news=60)
add("Totals", "Swing total", "Weighted mean of layer scores", str(S), r(sum(W[k] * S[k] for k in W) / 100))
have = {k: v for k, v in S.items() if k != "derivatives"}
w = sum(W[k] for k in have)
add("Totals", "Swing total, stock without futures", "Drop the layer and rescale (5% missing, so allowed)", "same, derivatives missing", r(sum(W[k] * have[k] for k in have) / w))
add("Totals", "Too much missing", "No signal if over 20% of weight is missing", "swing with chart and derivatives missing", dict(missing_weight=25, signal=False))

# ---------- regime ----------
add("Regime", "Panic comes first", "VIX above its 90th percentile, or Nifty down over 5% in 5 sessions", "VIX percentile 93; Nifty above its 200-day average", "panic")
add("Regime", "Up", "Nifty > 200-day, 50-day > 200-day, breadth over 55%", "VIX percentile 40; Nifty 5-day +1%; both true; breadth 61%", "up")
add("Regime", "Down", "Nifty < 200-day and breadth under 40%", "VIX percentile 70; Nifty 5-day -2%; below; breadth 34%", "down")
add("Regime", "Sideways", "Anything else", "VIX percentile 50; Nifty above 200-day; breadth 48%", "sideways")


# ---------- sizing ----------
def size(account, risk, entry, stop):
    by_risk, by_cap = floor(account * risk / (entry - stop)), floor(account * .10 / entry)
    q = min(by_risk, by_cap)
    return dict(by_risk=by_risk, by_10pct_cap=by_cap, quantity=q, loss_at_stop=r(q * (entry - stop), 2), actual_risk_pct=r(100 * q * (entry - stop) / account, 3))


add("Risk", "Swing size", "floor(account x risk / (entry - stop)), capped at 10% of account", "account 500,000; risk 1%; entry 420; ATR 9, so stop 402", size(5e5, .01, 420, 402),
    "The 10% cap decides the size, not the 1% risk")
add("Risk", "Swing size, wide stop", "Same", "entry 420; stop 370", size(5e5, .01, 420, 370))
add("Risk", "Intraday size", "Same", "account 500,000; risk 0.25%; entry 420; stop 415", size(5e5, .0025, 420, 415), "The cap decides here too")
add("Risk", "Swing size in a down market", "Risk is halved", "risk 0.5%; entry 420; stop 370", size(5e5, .005, 420, 370))
add("Risk", "Target", "Swing: entry + 2 x risk. Intraday: entry + 1.5 x risk", "swing 420 / 402; intraday 420 / 415", dict(swing=456, intraday=427.5))
add("Risk", "Drawdown halt", "Fall from the highest value so far; swing halts at 10%", "values 500,000; 530,000; 476,000", dict(drawdown_pct=r(100 * (1 - 476 / 530), 2), halt=True))


# ---------- charges ----------
def charges(value, side, intraday=False):
    c = dict(brokerage=min(.0003 * value, 20) if intraday else 0,
             stt=(.00025 * value if side == "sell" else 0) if intraday else .001 * value,
             exchange=.0000307 * value, sebi=value * 1e-6,
             stamp=(value * (.00003 if intraday else .00015)) if side == "buy" else 0,
             depository=15.34 if side == "sell" and not intraday else 0)
    c["gst"] = .18 * (c["brokerage"] + c["exchange"] + c["sebi"])
    return {k: r(v, 2) for k, v in c.items()} | dict(total=r(sum(c.values()), 2))


buy, sell = charges(119 * 420, "buy"), charges(119 * 456, "sell")
add("Costs", "Delivery buy", "Zerodha rates in RESEARCH.md", "119 shares at 420", buy, "Before contract-note rounding; STT and stamp duty are rounded to the rupee on a real note")
add("Costs", "Delivery sell", "Same, plus the depository charge", "119 shares at 456", sell)
add("Costs", "Intraday round trip", "Same", "119 shares, buy 420, sell 427.5",
    r(charges(119 * 420, "buy", True)["total"] + charges(119 * 427.5, "sell", True)["total"], 2))
win = 119 * 36 - buy["total"] - sell["total"]
loss_sell = charges(119 * 402, "sell")
loss = -(119 * 18) - buy["total"] - loss_sell["total"]

# ---------- simulator ----------
ev = .38 * win + .50 * loss + .12 * 200
add("Simulator", "Expected value", "Sum of probability x result after costs", f"target 38% = {r(win, 2)}; stop 50% = {r(loss, 2)}; time exit 12% = 200", r(ev, 2))
add("Simulator", "Break-even hit rate", "loss / (win + loss), after costs", "same win and loss", r(-loss / (win - loss)))
worst = [-4000, -3000, -2500, -2300, -2200]
add("Simulator", "Average of the worst 5%", "Mean of the worst 5% of results", "100 results whose worst five are " + str(worst), sum(worst) / 5)
add("Simulator", "Gap through the stop", "Fill at the gap price, not the stop", "stop 402; next open 391; 119 shares bought at 420", 119 * (391 - 420), "Before costs")

# ---------- reporting ----------
add("Reporting", "Calibration gap", "Predicted hit rate minus actual hit rate", "50 trades predicted at 40% on average; 17 hit", dict(predicted=40, actual=34, gap_points=6))
add("Reporting", "Ledger check", "Cash + holdings at cost = starting cash - charges + realised profit", f"start 500,000; buy 119 at 420; charges {buy['total']}",
    dict(cash=r(5e5 - 119 * 420 - buy["total"], 2), holdings_at_cost=119 * 420, sum=r(5e5 - buy["total"], 2)))

# ---------- patterns (yes/no examples) ----------
P = [
    ("Pivot high", "High not beaten by 5 bars either side; known only after those 5 bars", "high 110 at bar 20; bars 15-25 otherwise peak at 108", "pivot at bar 20, usable from bar 25"),
    ("Support or resistance", "2 or more pivots within 0.5 ATR", "ATR 4; pivot highs 110 and 111.5", "resistance at 110.75"),
    ("Breakout", "Close beyond the level by 0.25 ATR on 1.5x volume", "level 110.75; ATR 4; close 112; volume 1.6x", "yes (needs 111.75)"),
    ("Double bottom", "Lows within 3%, 10-60 bars apart, 5% swing between, close above the middle", "lows 100 and 102, 25 bars apart; middle high 108; close 109", "yes"),
    ("Head and shoulders", "Head 3% beyond shoulders that are within 3%; close through the neckline", "shoulders 110 and 111; head 116; neckline 102; close 101", "yes, a warning"),
    ("Cup and handle", "12-35% deep, 30-130 bars; handle 5-20 bars, retracing under a third", "rim 120, low 96, 60 bars; handle low 114 over 8 bars", "yes (20% deep, retrace 25%)"),
    ("Flag", "10% move within 10 bars; then 5-15 bars retracing under 38%", "100 to 112 in 8 bars; then low 108 over 7 bars", "yes (retrace 33%)"),
    ("Engulfing candle", "Body covers the previous opposite body, at support or resistance", "previous 105 to 103; today 102.5 to 105.5, at support", "yes"),
]
for row in P:
    add("Chart patterns", *row)


def show(v):
    if isinstance(v, dict):
        return "; ".join(f"{k.strip('_').replace('_', ' ')} **{show(x).strip('*')}**" for k, x in v.items())
    if isinstance(v, bool):
        return "**yes**" if v else "**no**"
    return f"**{v:,}**" if isinstance(v, (int, float)) else f"**{v}**"


out = ["# Worked examples", "",
       "Every formula with made-up inputs and the expected answer. The engine's tests must match these.",
       "This file is written by `tools/worked_examples.py`, so change the script and not this page.", ""]
for section in dict.fromkeys(e["section"] for e in examples):
    out += [f"## {section}", "", "| Example | Rule | Inputs | Expected |", "| --- | --- | --- | --- |"]
    for e in (e for e in examples if e["section"] == section):
        inputs = e["inputs"].replace("global_", "global").strip("{}").replace("'", "")
        out.append(f"| {e['name']} | {e['rule']} | {inputs} | {show(e['expected'])}{'. ' + e['note'] if e['note'] else ''} |")
    out.append("")
(ROOT / "docs/WORKED_EXAMPLES.md").write_text("\n".join(out), encoding="utf-8")
fx = ROOT / "tests/fixtures/worked_examples.json"
fx.parent.mkdir(parents=True, exist_ok=True)
fx.write_text(json.dumps(examples, indent=1), encoding="utf-8")
print(len(examples), "examples")
