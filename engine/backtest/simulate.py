"""Walks forward one session at a time: exits first, then entries at the open after the signal."""

from bisect import bisect_right
from math import floor

from .costs import delivery


def run(data: dict, days: list, picks: dict, moods: dict, config: dict, params: dict | None = None,
        halt: bool = False, min_score: float | None = None) -> dict:
    rules, costs, test = config["rules"], config["costs"], config["backtest"]
    swing = rules["desks"]["swing"]
    params = params or {}
    stop_atr = params.get("stop_atr_multiple", swing["stop_atr_multiple"])
    target_r = params.get("target_r", swing["target_r"])
    trail_atr = params.get("trailing_stop_atr_multiple", test["trailing_stop_atr_multiple"])  # 0: no trailing
    max_sessions = params.get("max_sessions", swing["max_sessions"])
    slip = test["slippage_pct"] / 100
    start_cash = rules["risk"]["starting_cash_per_desk"]
    cash, peak, halted_on = float(start_cash), float(start_cash), None
    positions, trades, curve, previous = {}, [], [], None

    def bar(symbol, day):
        b = data[symbol]
        i = bisect_right(b["date"], day) - 1
        return (i >= 0 and b["date"][i] == day, b, i)

    def value():
        return cash + sum(p["qty"] * p["last"] for p in positions.values())

    def close_position(symbol, day, price, why):
        nonlocal cash
        p = positions.pop(symbol)
        price *= 1 - slip
        charges = delivery(p["qty"] * price, "sell", costs)["total"]
        cash += p["qty"] * price - charges
        trades.append({"symbol": symbol, "entry_day": p["day"], "exit_day": day, "qty": p["qty"], "entry": p["entry"],
                       "exit": price, "why": why, "pnl": p["qty"] * (price - p["entry"]) - charges - p["charges"],
                       "risk": p["qty"] * (p["entry"] - p["first_stop"])})

    for day in days:
        # 1. entries, at this session's open, from the previous session's signals
        equity = value()
        mood = moods.get(previous)
        if previous is not None and not (halt and halted_on):
            risk = swing["risk_per_trade_pct"] / 100
            if mood == "down":
                risk *= rules["regime"]["effects"]["down"]["risk_multiplier"]
            for pick in picks.get(previous, []):
                symbol = pick["symbol"]
                if len(positions) >= swing["max_open_positions"]:
                    break
                if symbol in positions or (min_score is not None and (pick["score"] or 0) < min_score):
                    continue
                found, b, i = bar(symbol, day)
                if not found:
                    continue
                stop = pick["close"] - stop_atr * pick["atr"]
                entry = b["open"][i] * (1 + slip)
                if b["open"][i] <= stop or entry <= stop:
                    continue  # opened through the stop: the idea is cancelled
                qty = min(floor(equity * risk / (entry - stop)),
                          floor(equity * rules["risk"]["max_position_pct"] / 100 / entry))
                charges = delivery(qty * entry, "buy", costs)["total"] if qty > 0 else 0
                if qty <= 0 or qty * entry + charges > cash:
                    continue
                cash -= qty * entry + charges
                positions[symbol] = {"qty": qty, "entry": entry, "day": day, "stop": stop, "first_stop": stop,
                                     "target": entry + target_r * (entry - stop) if target_r else float("inf"), "atr": pick["atr"],
                                     "sessions": 0, "charges": charges, "last": entry, "high": entry}
        # 2. exits, including for today's entries (stop counts before target)
        for symbol in list(positions):
            p = positions[symbol]
            found, b, i = bar(symbol, day)
            if not found:
                # no trading: after a long gap the shares are written off at the last price
                if i >= 0 and (day - b["date"][i]).days > 30:
                    close_position(symbol, day, p["last"], "stopped trading")
                continue
            p["sessions"] += 1
            open_, high, low, close = b["open"][i], b["high"][i], b["low"][i], b["close"][i]
            entered_today = p["day"] == day
            if not entered_today and open_ <= p["stop"]:
                close_position(symbol, day, open_, "gap below stop")
            elif low <= p["stop"]:
                close_position(symbol, day, p["stop"], "stop" if p["stop"] == p["first_stop"] else "trailing stop")
            elif not entered_today and open_ >= p["target"]:
                close_position(symbol, day, open_, "target")
            elif high >= p["target"]:
                close_position(symbol, day, p["target"], "target")
            elif p["sessions"] >= max_sessions:
                close_position(symbol, day, close, "time")
            else:
                p["last"], p["high"] = close, max(p["high"], close)
                if trail_atr:
                    p["stop"] = max(p["stop"], p["high"] - trail_atr * p["atr"])
        total = value()
        peak = max(peak, total)
        if not halted_on and 100 * (1 - total / peak) >= swing["halt"]["drawdown_pct"]:
            halted_on = day
        curve.append((day, total))
        previous = day
    return {"trades": trades, "curve": curve, "halted_on": halted_on, "open": len(positions), "start": start_cash}


def measure(result: dict) -> dict:
    curve, trades, start = result["curve"], result["trades"], result["start"]
    if not curve:
        return {}
    peak, worst = start, 0.0
    for _, total in curve:
        peak = max(peak, total)
        worst = max(worst, 1 - total / peak)
    years = max((curve[-1][0] - curve[0][0]).days / 365.25, 1 / 365.25)
    end = curve[-1][1]
    wins = [t for t in trades if t["pnl"] > 0]
    return {
        "return_pct": 100 * (end / start - 1), "per_year_pct": 100 * ((end / start) ** (1 / years) - 1),
        "max_drawdown_pct": 100 * worst, "trades": len(trades),
        "win_pct": 100 * len(wins) / len(trades) if trades else 0,
        "average_r": sum(t["pnl"] / t["risk"] for t in trades) / len(trades) if trades else 0,
        "years": years,
    }
