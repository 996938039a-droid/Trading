"""Entry, stop and target read from the chart: resistance, support and pattern height (D31).

Only candles up to the given day are used. `test` compares them with the current method
(buy at the next open, stop by daily range) on the same swing signals.
"""

from bisect import bisect_right
from datetime import date, datetime
from math import floor

from engine.backtest import report, signals, simulate
from engine.backtest.costs import delivery
from engine.features import indicators as ind
from engine.ingest.store import Store

from . import daily, shapes


def pivots(values: list, p: int, start: int, end: int, pick) -> list[int]:
    """Days that are the highest (or lowest) of p candles each side, known by `end`."""
    return [k for k in range(max(p, start), end - p + 1) if values[k] == pick(values[k - p:k + p + 1])]


def levels(high: list, low: list, close: list, i: int, atr: float, c: dict) -> dict | None:
    p = c["pivot"]
    if i < c["lookback"] or not atr:
        return None
    now = close[i]
    start = max(0, i + 1 - c["shapes"]["lookback_candles"])
    near = now * (1 + c["resistance_within_pct"] / 100)
    found = [f for f in shapes.find(high[start:i + 1], low[start:i + 1], close[start:i + 1], atr, p, c["shapes"])
             if f["level"] <= near]
    if found:
        return from_shape(high, i, found[0], c)
    highs = [high[k] for k in pivots(high, p, i - c["lookback"], i, max)]
    above = sorted(h for h in highs if now < h <= now * (1 + c["resistance_within_pct"] / 100))
    if above:
        entry, entry_why = above[0], "resistance: the nearest earlier peak above the price"
    else:
        entry, entry_why = max(high[i - c["breakout_days"] + 1:i + 1]), f"the {c['breakout_days']}-day high"
    entry *= 1 + c["breakout_buffer_pct"] / 100      # through the level, not merely touching it
    lows = sorted((low[k] for k in pivots(low, p, i - c["lookback"], i, min)), reverse=True)
    stop, stop_why = entry * (1 - c["max_stop_pct"] / 100), f"the {c['max_stop_pct']}% limit: no support closer"
    for support in lows:
        level = support * (1 - c["support_buffer_pct"] / 100)
        if level < min(now, entry - c["min_stop_atr"] * atr):
            if level >= stop:
                stop, stop_why = level, "just under support: the nearest earlier low"
            break
    risk = entry - stop
    if risk <= 0:
        return None
    least = entry + c["reward_r_at_least"] * risk
    older = sorted(high[k] for k in pivots(high, p, i - 251, i, max) if high[k] >= least)
    height = entry + (entry - min(low[i - c["height_days"] + 1:i + 1]))
    if older:
        target, target_why = older[0], "the next resistance from the past year"
    elif height >= least:
        target, target_why = height, "the height of the recent pattern added to the entry"
    else:
        target, target_why = entry + c["fallback_target_r"] * risk, "twice the risk: nothing on the chart above"
    return {"entry": entry, "stop": stop, "target": target, "pattern": None, "entry_why": entry_why,
            "stop_why": stop_why, "target_why": target_why}


def from_shape(high: list, i: int, f: dict, c: dict) -> dict:
    entry = f["level"] * (1 + c["breakout_buffer_pct"] / 100)
    floor = f["under"] * (1 - c["support_buffer_pct"] / 100)
    stop = max(floor, entry * (1 - c["max_stop_pct"] / 100))
    risk = entry - stop
    least = entry + c["reward_r_at_least"] * risk
    target, target_why = entry + f["height"], f"the height of the {f['name']} added to the entry"
    if target < least:
        older = sorted(high[k] for k in pivots(high, c["pivot"], i - 251, i, max) if high[k] >= least)
        target, target_why = ((older[0], "the next resistance from the past year") if older
                              else (entry + c["fallback_target_r"] * risk, "twice the risk: the pattern is too small"))
    return {"entry": entry, "stop": stop, "target": target, "pattern": f["name"],
            "entry_why": f"breakout of the {f['name']}", "target_why": target_why,
            "stop_why": f"just under the {f['name']}" if stop == floor else f"the {c['max_stop_pct']}% limit"}


def backtest(data: dict, days: list, picks: dict, moods: dict, config: dict) -> dict:
    """The swing signals, bought only if the price reaches the chart entry."""
    c, rules, costs = config["strategies"]["levels"], config["rules"], config["costs"]
    swing, slip = rules["desks"]["swing"], config["backtest"]["slippage_pct"] / 100
    start = rules["risk"]["starting_cash_per_desk"]
    cash, held, waiting, trades, curve, previous = float(start), {}, {}, [], [], None
    at = {}

    def index(symbol, day):
        return at.setdefault(symbol, {d: n for n, d in enumerate(data[symbol]["date"])}).get(day)

    def close_position(symbol, day, price, why):
        nonlocal cash
        p = held.pop(symbol)
        price *= 1 - slip
        fee = delivery(p["qty"] * price, "sell", costs)["total"]
        cash += p["qty"] * price - fee
        trades.append({"symbol": symbol, "exit_day": day, "why": why, "risk": p["qty"] * (p["entry"] - p["first_stop"]),
                       "pnl": p["qty"] * (price - p["entry"]) - fee - p["charges"]})

    for day in days:
        for pick in picks.get(previous, []) if previous else []:
            symbol = pick["symbol"]
            i = index(symbol, previous)
            if symbol in held or symbol in waiting or i is None or (pick["score"] or 0) < rules["signals"]["min_total_score"]:
                continue
            b = data[symbol]
            if found := levels(b["high"], b["low"], b["close"], i, pick["atr"], c):
                waiting[symbol] = found | {"left": c["valid_sessions"], "mood": moods.get(previous)}
        for symbol in list(waiting):
            i = index(symbol, day)
            if i is None:
                continue
            w, b = waiting[symbol], data[symbol]
            w["left"] -= 1
            open_, high = b["open"][i], b["high"][i]
            dip = w.get("when") == "below"          # only a study uses this: buy a fall to the entry
            if b["low"][i] <= w["entry"] if dip else high >= w["entry"]:
                waiting.pop(symbol)
                entry = (min if dip else max)(open_, w["entry"]) * (1 + slip)
                if len(held) >= swing["max_open_positions"] or (not dip and open_ > w["entry"] * 1.03) or entry <= w["stop"]:
                    continue
                equity = cash + sum(p["qty"] * p["last"] for p in held.values())
                risk = swing["risk_per_trade_pct"] / 100
                if w["mood"] == "down":
                    risk *= rules["regime"]["effects"]["down"]["risk_multiplier"]
                qty = min(floor(equity * risk / (entry - w["stop"])),
                          floor(equity * rules["risk"]["max_position_pct"] / 100 / entry))
                fee = delivery(qty * entry, "buy", costs)["total"] if qty > 0 else 0
                if qty <= 0 or qty * entry + fee > cash:
                    continue
                cash -= qty * entry + fee
                # a dip buy that opened above the entry: the day's high may have come before the fall to it
                late = dip and open_ > w["entry"]
                held[symbol] = {"day": day, "late": late, "qty": qty, "entry": entry, "stop": w["stop"], "first_stop": w["stop"],
                                "target": w["target"], "atr": entry - w["stop"], "sessions": 0, "charges": fee,
                                "last": entry, "high": entry}
            elif w["left"] <= 0:
                waiting.pop(symbol)
        for symbol in list(held):
            p, i = held[symbol], index(symbol, day)
            if i is None:
                b = data[symbol]
                if (day - b["date"][bisect_right(b["date"], day) - 1]).days > 30:
                    close_position(symbol, day, p["last"], "stopped trading")
                continue
            b = data[symbol]
            # on the entry day the low may come before the buy, so it is assumed to come after: the stop counts
            high = b["close"][i] if p["late"] and p["day"] == day else b["high"][i]
            if done := simulate.step(p, b["open"][i], high, b["low"][i], b["close"][i], p["day"] == day,
                                     c["max_sessions"], 0):
                close_position(symbol, day, *done)
        curve.append((day, cash + sum(p["qty"] * p["last"] for p in held.values())))
        previous = day
    return {"trades": trades, "curve": curve, "start": start, "halted_on": None, "open": len(held)}


def test(store: Store, config: dict, now: datetime, say=print) -> dict:
    say("Loading prices")
    data, benchmark, vix, world = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["backtest"]["start"])
    say("Working out past swing signals (several minutes)")
    picks, moods, _ = signals.candidates(data, benchmark, vix, world, config, first)
    days = [d for d in benchmark["date"] if d >= first]
    out = {"halves": []}
    say("Testing both methods")
    for start, end in config["strategies"]["test"]["halves"]:
        span = [d for d in days if date.fromisoformat(start) <= d <= date.fromisoformat(end)]
        chart = simulate.measure(backtest(data, span, picks, moods, config))
        current = simulate.measure(simulate.run(data, span, picks, moods, config,
                                                min_score=config["rules"]["signals"]["min_total_score"]))
        out["halves"].append({"from": span[0].year, "to": span[-1].year, "chart": chart, "current": current,
                              "nifty": report.benchmark_figures(benchmark, span)})
    out["better"] = all(h["chart"]["per_year_pct"] > h["current"]["per_year_pct"]
                        and h["chart"]["max_drawdown_pct"] <= h["current"]["max_drawdown_pct"] for h in out["halves"])
    return out


def describe(result: dict) -> list[str]:
    lines = ["Chart levels against the current method (same swing signals, costs and account)."]
    for h in result["halves"]:
        for name, key in (("Chart levels", "chart"), ("Current", "current")):
            m = h[key]
            lines.append(f"{h['from']}-{h['to']} {name}: {m['per_year_pct']:+.1f}% a year, worst fall {m['max_drawdown_pct']:.0f}%, "
                         f"{m['trades']} trades, {m['win_pct']:.0f}% won. Nifty {h['nifty']['per_year_pct']:+.1f}%.")
    lines.append("Result: chart levels " + ("do better in both periods." if result["better"] else "do NOT clearly do better."))
    return lines
