"""Momentum, traded once a month with fake money.

The ranking is the one tested in engine/backtest/candidates.py. On the first run of a month it ranks
stocks on the closes of the last session of the previous month and writes sales and buys. They fill
at the first open after they were written, so a late morning run delays them instead of losing them.
"""

from datetime import datetime, time
from math import floor

from engine import control
from engine.backtest.costs import delivery
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import flags, impact
from engine.paper import broker
from engine.strategies import model

YEAR, MONTH = 252, 21


def score(kind: str, close: list, i: int) -> float | None:
    """Higher is better. Uses candles up to i only."""
    if i < YEAR:
        return None
    year = close[i - YEAR:i + 1]
    if kind == "near_high":
        return close[i] / max(year)
    moves = [b / a - 1 for a, b in zip(year, year[1:])]
    mean = sum(moves) / len(moves)
    vol = (sum((m - mean) ** 2 for m in moves) / len(moves)) ** 0.5
    if not vol:
        return None
    if kind == "low_vol":
        return -vol
    return (close[i - MONTH] / close[i - YEAR] - 1) / vol      # momentum skips the latest month


def ranked(kind: str, market, day) -> list[str]:
    found = []
    for symbol in market.strength(day):            # the month's liquid stocks
        s = market.stocks[symbol]
        value = score(kind, s.close, s.index[day])
        if value is not None:
            found.append((value, symbol))
    return [symbol for _, symbol in sorted(found, reverse=True)]


def decide(rules: dict, market, day, held: dict, avoid=(), order=None) -> list[tuple[str, str]]:
    """(symbol, side) for this month, sales first, from candles up to `day`."""
    order = ranked("momentum", market, day) if order is None else order
    if rules["filtered"] and not market.open_for_buys(day):
        order = []
    place = {symbol: n for n, symbol in enumerate(order)}
    sells = [s for s in held if place.get(s, rules["keep"]) >= rules["keep"]]
    room = rules["hold"] - (len(held) - len(sells))
    buys = [s for s in order[:rules["keep"]] if s not in held and s not in avoid][:max(0, room)]
    return [(s, "sell") for s in sells] + [(s, "buy") for s in buys]


def run(store: Store, config: dict, now: datetime, market, days: list, fresh: bool, say=print) -> None:
    cutoff, today = utc(now), now.astimezone(IST).date()
    opens = time.fromisoformat(config["paper"]["market_opens_at"])
    slip, costs = config["backtest"]["slippage_pct"] / 100, config["costs"]
    for name, rules in config["strategies"]["monthly"].items():
        state, held = broker.account(store, name, config), broker.positions(store, name)
        for symbol, p in held.items():
            broker.adjust_for_splits(store, symbol, p)
        for day in [d for d in days if state["last_day"] and d > state["last_day"]]:
            waiting = store.query("select symbol, signal_day, side from strategy_orders where desk = ? and status = 'waiting' "
                                  "and created_at < ? order by side desc, score desc", name,
                                  utc(datetime.combine(day, opens, IST)))
            equity = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
            bad = flags.flagged(store, config, utc(datetime.combine(day, opens, IST)))
            news = impact.Reader(store, utc(datetime.combine(day, opens, IST)))
            for symbol, signal_day, side in waiting:
                found, note = broker.bar(store, symbol, day, cutoff), ""
                if side == "buy" and symbol in bad:
                    note = f"red flag: {bad[symbol]}"
                elif side == "buy" and (against := news.blocks(symbol)):
                    note = against
                elif side == "sell" and symbol in held and found:
                    p, price = held.pop(symbol), found[0] * (1 - slip)
                    fee = delivery(p["qty"] * price, "sell", costs)["total"]
                    state["cash"] += p["qty"] * price - fee
                    store.put("paper_fills", [{"desk": name, "symbol": symbol, "date": day, "side": "sell",
                                               "qty": p["qty"], "price": price, "charges": fee}])
                    store.put("paper_trades", [{"desk": name, "symbol": symbol, "entry_day": p["day"], "exit_day": day,
                                                "qty": p["qty"], "entry": p["entry"], "exit": price, "why": "fell down the list",
                                                "pnl": p["qty"] * (price - p["entry"]) - fee - p["charges"]}])
                elif side == "buy" and symbol not in held and found and len(held) < rules["hold"]:
                    price = found[0] * (1 + slip)
                    qty = floor(min(equity / rules["hold"], state["cash"] * 0.995) / price)
                    if qty > 0:
                        fee = delivery(qty * price, "buy", costs)["total"]
                        state["cash"] -= qty * price + fee
                        held[symbol] = {"day": day, "ref_day": day, "ref_close": found[3], "qty": qty, "entry": price,
                                        "stop": 0.0, "first_stop": 0.0, "target": float("inf"), "atr": 0.0,
                                        "sessions": 0, "charges": fee, "last": found[3], "high": price}
                        store.put("paper_fills", [{"desk": name, "symbol": symbol, "date": day, "side": "buy",
                                                   "qty": qty, "price": price, "charges": fee}])
                    else:
                        note = "not affordable"
                else:
                    note = "no price that day, or nothing to do"
                store.query("update strategy_orders set status = ?, note = ? where desk = ? and symbol = ? and signal_day = ?",
                            "cancelled" if note else "filled", note, name, symbol, signal_day)
            for symbol in list(held):
                why, found = news.sell(symbol), broker.bar(store, symbol, day, cutoff)
                if why and found and held[symbol]["day"] < day:
                    p, price = held.pop(symbol), found[0] * (1 - slip)
                    fee = delivery(p["qty"] * price, "sell", costs)["total"]
                    state["cash"] += p["qty"] * price - fee
                    store.put("paper_fills", [{"desk": name, "symbol": symbol, "date": day, "side": "sell",
                                               "qty": p["qty"], "price": price, "charges": fee}])
                    store.put("paper_trades", [{"desk": name, "symbol": symbol, "entry_day": p["day"], "exit_day": day,
                                                "qty": p["qty"], "entry": p["entry"], "exit": price, "why": why,
                                                "pnl": p["qty"] * (price - p["entry"]) - fee - p["charges"]}])
                    say(f"  {name}: fake sold {symbol} at {price:,.2f} ({why})")
            for symbol, p in held.items():
                if found := broker.bar(store, symbol, day, cutoff):
                    p["last"], p["high"] = found[3], max(p["high"], found[3])
            total = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
            state["peak"], state["last_day"] = max(state["peak"], total), day
            store.put("paper_equity", [{"desk": name, "date": day, "value": total}])
        state["last_day"] = state["last_day"] or days[-1]
        state["started"] = state["started"] or today
        store.query("delete from paper_positions where desk = ?", name)
        store.put("paper_positions", [{"desk": name, "symbol": s} | {k: p[k] for k in broker.POSITION[1:]} for s, p in held.items()])
        store.put("paper_accounts", [{"desk": name} | state])

        month_end = model.latest_month_end(days, today)
        since = utc(datetime.combine(today.replace(day=1), time.min, IST))
        if not fresh or not month_end or store.query("select count(*) from strategy_orders where desk = ? and created_at >= ?",
                                                     name, since)[0][0]:
            continue
        order = None
        if rules.get("ranking") == "model":
            try:
                order = model.ranking(store, config, now, month_end, say)
            except Exception as problem:                    # the other accounts and the morning run carry on
                say(f"  {name}: no ranking, so no orders ({type(problem).__name__}: {problem})")
            if not order:
                continue
        news = impact.Reader(store, cutoff)
        avoid = set(flags.flagged(store, config, cutoff)) | {s for s in (order if order is not None else ranked("momentum", market, month_end))[:rules["keep"]] if news.blocks(s)}
        orders = [(s, side) for s, side in decide(rules, market, month_end, held, avoid, order) if side == "sell" or not control.paused()]
        store.put("strategy_orders", [{"desk": name, "symbol": s, "signal_day": month_end, "created_at": cutoff, "side": side,
                                       "close": None, "stop": None, "target": None, "score": len(orders) - n,
                                       "status": "waiting", "note": ""} for n, (s, side) in enumerate(orders)])
        if orders:
            say(f"  {name}: {len(orders)} order(s) written from {month_end}")
