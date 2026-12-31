"""Walks forward one session at a time: exits first, then entries at the open after the signal."""

from bisect import bisect_right
from math import floor

from .costs import delivery


def open_position(pick: dict, open_price: float, equity: float, risk: float, cash: float, config: dict,
                  stop_atr: float, target_r: float) -> dict | None:
    """Size a buy at this open. None if the idea is cancelled or cannot be afforded."""
    stop = pick["close"] - stop_atr * pick["atr"]
    entry = open_price * (1 + config["backtest"]["slippage_pct"] / 100)
    if open_price <= stop or entry <= stop:
        return None  # opened through the stop
    qty = min(floor(equity * risk / (entry - stop)),
              floor(equity * config["rules"]["risk"]["max_position_pct"] / 100 / entry))
    charges = delivery(qty * entry, "buy", config["costs"])["total"] if qty > 0 else 0
    if qty <= 0 or qty * entry + charges > cash:
        return None
    return {"qty": qty, "entry": entry, "stop": stop, "first_stop": stop, "atr": pick["atr"], "sessions": 0,
            "target": entry + target_r * (entry - stop) if target_r else float("inf"),
            "charges": charges, "last": entry, "high": entry}


def step(p: dict, open_: float, high: float, low: float, close: float, entered_today: bool,
         max_sessions: int, trail_atr: float) -> tuple[float, str] | None:
    """One session for one holding: (exit price, reason), or None to keep it. The stop counts first."""
    p["sessions"] += 1
    if not entered_today and open_ <= p["stop"]:
        return open_, "gap below stop"
    if low <= p["stop"]:
        return p["stop"], "stop" if p["stop"] == p["first_stop"] else "trailing stop"
    if not entered_today and open_ >= p["target"]:
        return open_, "target"
    if high >= p["target"]:
        return p["target"], "target"
    if p["sessions"] >= max_sessions:
        return close, "time"
    p["last"], p["high"] = close, max(p["high"], close)
    if trail_atr:
        p["stop"] = max(p["stop"], p["high"] - trail_atr * p["atr"])
    return None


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
                position = open_position(pick, b["open"][i], equity, risk, cash, config, stop_atr, target_r)
                if position is None:
                    continue
                cash -= position["qty"] * position["entry"] + position["charges"]
                positions[symbol] = position | {"day": day}
        # 2. exits, including for today's entries (stop counts before target)
        for symbol in list(positions):
            p = positions[symbol]
            found, b, i = bar(symbol, day)
            if not found:
                # no trading: after a long gap the shares are written off at the last price
                if i >= 0 and (day - b["date"][i]).days > 30:
                    close_position(symbol, day, p["last"], "stopped trading")
                continue
            done = step(p, b["open"][i], b["high"][i], b["low"][i], b["close"][i], p["day"] == day, max_sessions, trail_atr)
            if done:
                close_position(symbol, day, *done)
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
