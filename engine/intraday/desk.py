"""The intraday desk as one function of the day's closed one-minute bars.

Replay and live use it, so a replayed day and a watched day follow identical rules. It walks
minute by minute: a signal on a closed bar is filled at the next bar's open. Long only.
"""

from datetime import datetime, time, timedelta

from engine.backtest import costs as charges
from engine.ingest.candles import IST
from engine.strategies import shapes

MINUTE = timedelta(minutes=1)


def clock(text: str) -> time:
    return time.fromisoformat(text)


def missing_minutes(bars: list[dict], opens: time, until: datetime) -> int:
    """Holes between the open and the last minute that should be there."""
    start = datetime.combine(until.date(), opens, until.tzinfo)
    expected = int((until - start) / MINUTE)
    return max(0, expected - sum(start <= b["ts"] < until for b in bars))


def setup(bars: list[dict], before: dict, config: dict) -> dict | None:
    """After the opening range: is the stock a candidate today?

    `before` holds yesterday's close and the usual volume traded by the end of the range.
    """
    rules, day = config["rules"]["desks"]["intraday"], config["intraday"]
    opens = clock(day["market_open"])
    if not bars:
        return None
    start = datetime.combine(bars[0]["ts"].date(), opens, bars[0]["ts"].tzinfo)
    end = start + timedelta(minutes=rules["opening_range_minutes"])
    first = [b for b in bars if start <= b["ts"] < end]
    if not first or first[0]["ts"] != start or missing_minutes(first, opens, end) > day["max_missing_minutes"]:
        return None
    gap = 100 * (first[0]["open"] / before["close"] - 1)
    relative = sum(b["volume"] for b in first) / before["volume"] if before["volume"] else 0
    if gap < rules["gap_pct_at_least"] and relative < rules["relative_volume_at_least"]:
        return None
    return {"high": max(b["high"] for b in first), "low": min(b["low"] for b in first), "from": end,
            "gap_pct": gap, "relative_volume": relative}


def chart(past: list[dict], found: dict, before: dict, config: dict) -> tuple[float, float, float, str]:
    """Entry, stop, target and the pattern's name, from today's candles and earlier peaks (D31).

    `past` is what is already known.
    """
    all_rules = config["strategies"]["levels"]
    c, support = all_rules["intraday"], all_rules["support_buffer_pct"] / 100
    lows = [min(b["low"] for b in past[i:i + 5]) for i in range(0, len(past), 5)]
    highs = [max(b["high"] for b in past[i:i + 5]) for i in range(0, len(past), 5)]
    whole = len(past) // 5       # patterns are read from finished 5-minute candles only
    closes = [past[i + 4]["close"] for i in range(0, whole * 5, 5)]
    seen = shapes.find(highs[:whole], lows[:whole], closes, shapes.usual_range(highs[:whole], lows[:whole]), c["pivot"],
                       all_rules["shapes"])
    if seen:
        f = seen[0]
        entry = f["level"] * (1 + c["breakout_buffer_pct"] / 100)
        stop = min(f["under"] * (1 - support / 5), entry * (1 - c["min_stop_pct"] / 100))
        risk = entry - stop
        target = entry + f["height"]
        if target < entry + all_rules["reward_r_at_least"] * risk:
            target = entry + all_rules["fallback_target_r"] * risk
        return entry, stop, target, f["name"]
    p, high = c["pivot"], before.get("high")
    last = past[-1]["close"] if past else 0
    peaks_today = [(highs[k], k) for k in range(p, len(highs) - p) if highs[k] == max(highs[k - p:k + p + 1]) and highs[k] > last]
    if past and peaks_today:
        entry, k = min(peaks_today)
        left, right = min(lows[max(0, k - 12):k]), min(lows[k + 1:])
        twin = abs(left / right - 1) <= c["twin_lows_within_pct"] / 100
        pattern = "double-bottom neckline" if twin else "pullback (flag) high"
    else:
        entry, pattern = found["high"], "first 15 minutes' high"
        if high and entry < high <= entry * (1 + c["yesterday_high_within_pct"] / 100):
            entry, pattern = high, "yesterday's high"
    entry *= 1 + c["breakout_buffer_pct"] / 100
    stop = found["low"]
    for k in range(len(lows) - p - 1, p - 1, -1):     # the latest swing low first
        level = lows[k] * (1 - support / 5)
        if lows[k] == min(lows[k - p:k + p + 1]) and level <= entry * (1 - c["min_stop_pct"] / 100):
            stop = max(level, found["low"])
            break
    risk = max(entry - stop, entry * c["min_stop_pct"] / 100)
    stop = entry - risk
    least = entry + all_rules["reward_r_at_least"] * risk
    peaks = sorted(v for v in [*before.get("peaks", []), high or 0] if v >= least)
    height = entry + (found["high"] - found["low"])
    target = peaks[0] if peaks else height if height >= least else entry + all_rules["fallback_target_r"] * risk
    return entry, stop, target, pattern


def trigger(kind: str, bar: dict, past: list[dict], vwap: float, above: float, found: dict, before: dict,
            config: dict) -> float | None:
    """The stop for a signal on this closed bar, or None. `past` is this stock's earlier bars today."""
    if kind == "orb":
        return found["low"] if bar["close"] > found["high"] and bar["close"] > vwap else None
    c = config["strategies"]["intraday"][kind]
    if kind == "vwap":
        recent = past[-c["pullback_minutes"]:]
        if len(past) < c["wait_minutes"] or above < c["above_vwap_share"] or bar["close"] <= vwap:
            return None
        if bar["close"] <= max(b["high"] for b in past[-c["trigger_minutes"]:]):
            return None
        if min(b["low"] for b in recent) > vwap * (1 + c["touch_pct"] / 100):
            return None
        stop = min(b["low"] for b in recent)
    else:
        level = before.get("high")
        if not level or not past or not past[-1]["close"] <= level < bar["close"] or bar["close"] <= vwap:
            return None
        if bar["volume"] < c["volume_multiple"] * sum(b["volume"] for b in past) / len(past):
            return None
        stop = min(b["low"] for b in [*past[-c["stop_minutes"] + 1:], bar])
    return stop if stop <= bar["close"] * (1 - c["min_stop_pct"] / 100) else None


def run_day(bars: dict[str, list[dict]], before: dict[str, dict], config: dict, equity: float, mood: str | None,
            now: datetime | None = None, watched=None, kind: str = "orb") -> dict:
    """Play one day up to `now` (all of it for a replay). Returns trades, open positions and candidates.

    `watched(moment)` says whether the program was running when a signal bar closed; an entry
    cannot be taken in hindsight.
    """
    rules, day = config["rules"]["desks"]["intraday"], config["intraday"]
    slip = config["backtest"]["slippage_pct"] / 100
    costs, opens = config["costs"], clock(day["market_open"])
    exit_at, last_entry = clock(rules["exit_at"]), clock(rules["no_entry_after"])
    target_r = rules["target_r"] if kind in ("orb", "levels") else config["strategies"]["intraday"][kind]["target_r"]
    risk = rules["risk_per_trade_pct"] / 100
    if mood == "down":
        risk *= config["rules"]["regime"]["effects"]["down"]["risk_multiplier"]

    closed = {s: [b for b in rows if now is None or b["ts"] + MINUTE <= now] for s, rows in bars.items()}
    candidates = {}
    for symbol, rows in closed.items():
        found = setup(rows, before[symbol], config) if symbol in before else None
        if found:
            candidates[symbol] = found
    timeline = sorted({b["ts"] for s in candidates for b in closed[s]})
    by_time = {s: {b["ts"]: b for b in closed[s]} for s in candidates}
    totals = {s: [0.0, 0, 0] for s in candidates}   # price x volume, volume, bars seen
    open_, pending, trades, done = {}, {}, [], set()
    past = {s: [] for s in candidates}
    over_vwap = dict.fromkeys(candidates, 0)
    cash, realised, losses, stopped = equity, 0.0, 0, ""

    def leave(symbol, moment, price, why):
        nonlocal cash, realised, losses
        p = open_.pop(symbol)
        price *= 1 - slip
        fee = charges.intraday(p["qty"] * price, "sell", costs)["total"]
        cash += p["qty"] * price - fee
        pnl = p["qty"] * (price - p["entry"]) - fee - p["charges"]
        realised += pnl
        losses = losses + 1 if pnl < 0 else 0
        trades.append({"symbol": symbol, "qty": p["qty"], "entry_at": p["entry_at"], "entry": p["entry"],
                       "stop": p["stop"], "target": p["target"], "exit_at": moment, "exit": price, "why": why,
                       "charges": fee + p["charges"], "pnl": pnl})

    for moment in timeline:
        # fills waiting from the previous bar happen at this bar's open
        for symbol in sorted(pending):
            bar = by_time[symbol].get(moment)
            if bar is None:
                continue
            stop, goal = pending.pop(symbol)
            entry = bar["open"] * (1 + slip)
            if stopped or moment.time() > last_entry or entry <= stop or len(open_) >= rules["max_open_positions"]:
                continue
            value = equity + realised
            qty = int(min(value * risk // (entry - stop), value * config["rules"]["risk"]["max_position_pct"] / 100 // entry,
                          cash // entry))
            if qty < 1:
                continue
            fee = charges.intraday(qty * entry, "buy", costs)["total"]
            cash -= qty * entry + fee
            open_[symbol] = {"qty": qty, "entry_at": moment, "entry": entry, "stop": stop,
                             "target": goal or entry + target_r * (entry - stop), "charges": fee, "last": entry}
            done.add(symbol)   # one trade a stock a day

        for symbol, found in candidates.items():
            bar = by_time[symbol].get(moment)
            if bar is None:
                continue
            total = totals[symbol]
            total[0] += (bar["high"] + bar["low"] + bar["close"]) / 3 * bar["volume"]
            total[1] += bar["volume"]
            total[2] += 1
            vwap = total[0] / total[1] if total[1] else bar["close"]
            earlier_bars = past[symbol][:]
            past[symbol].append(bar)
            over_vwap[symbol] += bar["close"] > vwap
            p = open_.get(symbol)
            if p:
                p["last"] = bar["close"]
                if moment.time() >= exit_at:
                    leave(symbol, moment, bar["open"], "forced exit")
                elif bar["low"] <= p["stop"]:
                    leave(symbol, moment, min(bar["open"], p["stop"]), "stop")
                elif bar["high"] >= p["target"]:
                    leave(symbol, moment, max(bar["open"], p["target"]), "target")
                continue
            if symbol in done or symbol in pending or moment < found["from"] or stopped:
                continue
            if mood in (None, "panic") or (moment + MINUTE).time() > last_entry or not total[1]:
                continue
            if total[2] + day["max_missing_minutes"] < (moment - datetime.combine(moment.date(), opens, moment.tzinfo)) / MINUTE + 1:
                continue   # too many holes in this stock's data
            goal = None
            if kind == "levels":
                entry_at, stop, goal, _ = chart(earlier_bars, found, before[symbol], config)
                if not (bar["close"] > entry_at and bar["close"] > vwap):
                    stop = None
            else:
                stop = trigger(kind, bar, earlier_bars, vwap, over_vwap[symbol] / total[2], found, before[symbol], config)
            if stop is not None:
                if watched is None or watched(moment + MINUTE):
                    pending[symbol] = (stop, goal)
                else:
                    done.add(symbol)   # the breakout happened while nobody was watching

        if not stopped:
            open_pnl = sum(p["qty"] * (p["last"] - p["entry"]) - p["charges"] for p in open_.values())
            if realised + open_pnl <= -equity * rules["halt"]["daily_loss_pct"] / 100:
                stopped, pending = "daily loss limit", {}
                for symbol in list(open_):
                    leave(symbol, moment, open_[symbol]["last"], "daily loss limit")
            elif losses >= rules["halt"]["straight_losses"]:
                stopped, pending = f"{losses} losses in a row", {}

    # a stock whose bars stopped before the exit time is closed at its last price
    over = now is None or now.time() >= exit_at
    for symbol in list(open_):
        if over:
            leave(symbol, timeline[-1], open_[symbol]["last"], "forced exit")
    return {"trades": trades, "open": open_, "candidates": candidates, "halted": stopped, "pnl": realised}
