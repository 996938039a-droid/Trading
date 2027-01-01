"""One combined signal from the patterns on daily and weekly candles, trend, strength, market and news.

The price part uses only candles up to the day asked about, so engine/backtest/verdict.py can test it.
"""

from engine.features import indicators as ind

from . import candles, lines, shapes

STRENGTH_SESSIONS = 63


def lean(found: list[dict]) -> int:
    """+2 or -2 when every clear pattern points one way and one has broken out, +1 or -1 while forming."""
    sides = {f["side"] for f in found}
    if len(sides) != 1:
        return 0
    broke = any(f.get("status", "").startswith("broke") for f in found)
    return (2 if broke else 1) * (1 if sides == {"up"} else -1)


def volume_sign(rows: list, times: float) -> int:
    """+1 or -1 when the last day rose or fell on heavy volume."""
    if len(rows) < 21:
        return 0
    usual = sum(r[5] or 0 for r in rows[-21:-1]) / 20
    if not usual or (rows[-1][5] or 0) < times * usual or rows[-1][4] == rows[-2][4]:
        return 0
    return 1 if rows[-1][4] > rows[-2][4] else -1


def read(rows: list, today, nifty: list, config: dict, weekly: list | None = None) -> list[tuple[int, str]]:
    """(points, reason) from daily rows [date, open, high, low, close, volume] ending on `today`.

    `nifty` is the index's closes up to the same day.
    """
    points, c = config["strategies"]["verdict"]["points"], config["strategies"]["levels"]
    days, opens, high, low, close = ([r[k] for r in rows] for k in (0, 1, 2, 3, 4))
    out, i = [], len(rows) - 1

    def add(value, reason):
        if value:
            out.append((value, reason))

    if len(close) >= 200:
        fast, slow = sum(close[-50:]) / 50, sum(close[-200:]) / 200
        if close[i] > fast > slow:
            add(points["trend_up"], "Uptrend: above its 50-day average, which is above the 200-day")
        elif close[i] < slow:
            add(points["trend_down"], "Downtrend: below its 200-day average")
    start = max(0, len(rows) - c["shapes"]["lookback_candles"])
    atr = ind.atr_all(high[start:], low[start:], close[start:])[-1] if len(rows) > 15 else None
    if atr:
        found = shapes.read(days[start:], high[start:], low[start:], close[start:], atr, c["pivot"], c["shapes"])
        value = lean(found)
        add(value * points["daily_pattern"], f"Daily pattern pointing {'up' if value > 0 else 'down'}: "
            + ", ".join(f"{f['name']} ({f['status']})" for f in found))
        signs = [s for s in candles.read(days, opens, high, low, close, shapes.usual_range(high, low)) if s["side"] in ("up", "down")]
        net = sum(1 if s["side"] == "up" else -1 for s in signs)
        add(points["candle_signals"] * ((net > 0) - (net < 0)),
            f"Recent candles lean {'up' if net > 0 else 'down'}: " + ", ".join(s["name"] for s in signs))
    stretched = lines.band_signals(close, config)
    names = [s["name"] for s in stretched["signals"]] if stretched else []
    if "above the top envelope line" in names:
        add(points["above_envelope"], "Above the top envelope line: stretched, and swing buys here did worse on past prices")
    elif "above the top Bollinger band" in names:
        add(points["above_bollinger"], "Above the top Bollinger band: stretched")
    heavy = volume_sign(rows, config["strategies"]["verdict"]["volume_times"])
    add(points["volume"] * heavy, f"Heavy volume on a {'rising' if heavy > 0 else 'falling'} day")
    weeks = shapes.weeks(rows[-650:], today) if weekly is None else weekly
    if len(weeks) > 15:
        w_high, w_low, w_close = ([r[k] for r in weeks] for k in (2, 3, 4))
        found = shapes.read([r[0] for r in weeks], w_high, w_low, w_close, ind.atr_all(w_high, w_low, w_close)[-1],
                            c["shapes"]["weekly_pivot"], c["shapes"])
        value = lean(found)
        add(value * points["weekly_pattern"], f"Weekly pattern pointing {'up' if value > 0 else 'down'}: "
            + ", ".join(f["name"] for f in found))
    n = STRENGTH_SESSIONS
    if len(close) > n and len(nifty) > n:
        lead = close[i] / close[i - n] - nifty[-1] / nifty[-1 - n]
        add(points["strength"] * (1 if lead > 0 else -1), f"{'Stronger' if lead > 0 else 'Weaker'} than the Nifty over 3 months")
    average = config["strategies"]["common"]["market_filter_sma"]
    if len(nifty) >= average and nifty[-1] < sum(nifty[-average:]) / average:
        add(points["market_down"], f"The Nifty is below its {average}-day average")
    return out


def call(points: list, veto: list, config: dict) -> dict:
    """What the total means, for someone who does not hold the stock and for someone who does."""
    rules = config["strategies"]["verdict"]
    score = sum(p for p, _ in points)
    new = ("avoid" if veto or score <= rules["avoid_at_most"] else "buy" if score >= rules["buy_at_least"] else "wait")
    held = "exit" if veto or score <= rules["exit_at_most"] else "hold"
    return {"score": score, "new": new, "held": held, "veto": veto, "buy_at_least": rules["buy_at_least"],
            "for": [t for p, t in points if p > 0], "against": [t for p, t in points if p < 0]}
