"""The owner's strategy: buy when the 20-day average's rise speeds up, sell as it flattens.

The signal is the rate of change of the slope of the average, not the slope itself. Rules are in
docs/DECISIONS.md, numbers in config/strategies.yaml (`curve:`). The past test and the fake account use the
same `decide` and `advance`.
"""

from bisect import bisect_left
from datetime import datetime, time
from math import floor

from engine import control
from engine.backtest.costs import delivery
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import flags, impact
from engine.paper import broker


def figures(s, rules: dict) -> dict:
    """Lines for one stock. Each value uses that day and earlier only."""
    n, over, change, smooth = rules["average"], rules["slope_over"], rules["change_over"], rules["smooth"]
    average, atr = ind.sma_all(s.close, n), ind.atr_all(s.high, s.low, s.close)
    middle = (over - 1) / 2
    spread = sum((k - middle) ** 2 for k in range(over))
    slope, raw, speed = ([None] * len(s.close) for _ in range(3))
    for i in range(len(s.close)):
        part = average[i - over + 1:i + 1] if i >= over - 1 else []
        if part and None not in part and atr[i]:
            slope[i] = sum((k - middle) * v for k, v in enumerate(part)) / spread / atr[i]
        if i >= change and slope[i] is not None and slope[i - change] is not None:
            raw[i] = slope[i] - slope[i - change]
        last = raw[i - smooth + 1:i + 1] if i >= smooth - 1 else []
        if last and None not in last:
            speed[i] = sum(last) / smooth
    return {"average": average, "long": ind.sma_all(s.close, rules["rising_average"]), "atr": atr, "slope": slope, "speed": speed}


def lines_for(market, symbol: str, rules: dict) -> dict:
    cache = market.__dict__.setdefault("_curve", {})
    key = (symbol, *(rules[k] for k in ("average", "slope_over", "change_over", "smooth", "rising_average")))
    if key not in cache:                  # versions with other lengths must not share lines
        cache[key] = figures(market.stocks[symbol], rules)
    return cache[key]


def entry(s, f: dict, i: int, rules: dict) -> dict | None:
    days, band = rules["confirm_days"], rules["flat"]
    if i < days or f["long"][i] is None or f["long"][i - rules["rising_over"]] is None:
        return None
    recent, before = f["speed"][i - days + 1:i + 1], f["speed"][i - days]
    if before is None or None in recent or min(recent) <= band or before > band:
        return None
    if rules["need_rising"] and f["slope"][i] < band:
        return None
    above = s.close[i] - f["average"][i]
    if f["long"][i] <= f["long"][i - rules["rising_over"]] or not 0 < above <= rules["above_at_most"] * f["atr"][i]:
        return None
    return {"close": s.close[i], "stop": s.close[i] - rules["stop_moves"] * f["atr"][i]}


def leave(f: dict, i: int, since: int, halved: bool, rules: dict) -> tuple[str, str] | None:
    """(side, reason) for a holding bought after session `since`, or None to keep it."""
    days, band = rules["exit_days"], rules["flat"]
    speed, slope = f["speed"][i - days + 1:i + 1], f["slope"][i - days + 1:i + 1]
    if None in speed or None in slope:
        return None
    fading = max(speed) <= 0
    if rules["sell_all_on_fade"]:
        return ("sell", "the rise stopped speeding up") if fading else None
    if max(slope) < -band:
        return "sell", "the average turned down"
    if max(slope) < band and any(v is not None and v >= band for v in f["slope"][since:i + 1]):
        return "sell", "the average turned flat"
    if fading and not halved:
        return "sell_half", "the rise stopped speeding up"
    return None


def decide(market, day, held: dict, rules: dict) -> list[dict]:
    """What to do at the next open, from candles up to `day`: sales first, then buys, strongest first."""
    orders = []
    for symbol, p in held.items():
        s = market.stocks.get(symbol)
        i = s.index.get(day) if s else None
        if i is None:
            continue
        since = max(0, bisect_left(s.date, p["day"]) - 1)
        if found := leave(lines_for(market, symbol, rules), i, since, p.get("sold", 0) > 0, rules):
            orders.append({"symbol": symbol, "side": found[0], "why": found[1]})
    if not market.open_for_buys(day):
        return orders
    room = rules["max_open_positions"] - len(held) + sum(o["side"] == "sell" for o in orders)
    for symbol, strength in sorted(market.strength(day).items(), key=lambda kv: (-kv[1], kv[0])):
        if room <= 0:
            break
        if symbol in held:
            continue
        s = market.stocks[symbol]
        if found := entry(s, lines_for(market, symbol, rules), s.index[day], rules):
            orders.append({"symbol": symbol, "side": "buy", "score": strength, **found})
            room -= 1
    return orders


def advance(cash: float, held: dict, orders: list[dict], day, bar, sectors: dict, rules: dict, config: dict):
    """One session: waiting orders at the open, then the stops. Returns (cash, fills, trades, outcomes).

    A holding keeps what it cost (`cost`), what its sales have brought in (`banked`) and how many are gone
    (`sold`), so that a half sale and the later sale make one trade.
    """
    slip, costs, common = config["backtest"]["slippage_pct"] / 100, config["costs"], config["strategies"]["common"]
    fills, trades, outcomes = [], [], {}

    def sell(symbol, qty, price, side, why):
        nonlocal cash
        p = held[symbol]
        price *= 1 - slip
        fee = delivery(qty * price, "sell", costs)["total"]
        cash += qty * price - fee
        p["banked"] += qty * price - fee
        fills.append({"symbol": symbol, "date": day, "side": side, "qty": qty, "price": price, "charges": fee})
        if side == "sell_half":
            p["qty"] -= qty
            p["sold"] += qty
            return
        held.pop(symbol)
        total, pnl = qty + p["sold"], p["banked"] - p["cost"]
        trades.append({"symbol": symbol, "entry_day": p["day"], "exit_day": day, "qty": total, "entry": p["entry"],
                       "exit": (p["cost"] + pnl) / total, "why": why, "pnl": pnl})

    for order in orders:
        symbol, side, found = order["symbol"], order["side"], bar(order["symbol"])
        if side != "buy":
            if symbol in held and found:
                half = held[symbol]["qty"] // 2
                if side == "sell_half" and half:
                    sell(symbol, half, found[0], "sell_half", order["why"])
                else:
                    sell(symbol, held[symbol]["qty"], found[0], "sell", order["why"])
                outcomes[symbol] = ("filled", "sold")
            continue
        if symbol in held or len(held) >= rules["max_open_positions"]:
            outcomes[symbol] = ("cancelled", "already held or no free slot")
            continue
        if not found:
            outcomes[symbol] = ("cancelled", "no price that day")
            continue
        price = found[0]
        bought_at = price * (1 + slip)
        distance = order["close"] - order["stop"]
        if price <= order["stop"] or price > order["close"] * (1 + common["max_chase_pct"] / 100):
            outcomes[symbol] = ("cancelled", "opened too far from the signal")
            continue
        equity = cash + sum(p["qty"] * p["last"] for p in held.values())
        qty = min(floor(equity * common["risk_per_trade_pct"] / 100 / distance),
                  floor(equity * common["max_position_pct"] / 100 / bought_at))
        if sector := sectors.get(symbol):
            same = sum(p["qty"] * p["last"] for s, p in held.items() if sectors.get(s) == sector)
            qty = min(qty, floor((equity * rules["max_sector_pct"] / 100 - same) / bought_at))
        fee = delivery(qty * bought_at, "buy", costs)["total"] if qty > 0 else 0
        if qty <= 0 or qty * bought_at + fee > cash:
            outcomes[symbol] = ("cancelled", "no room in the account or its sector")
            continue
        cash -= qty * bought_at + fee
        stop = bought_at - distance
        held[symbol] = {"day": day, "qty": qty, "entry": bought_at, "stop": stop, "first_stop": stop,
                        "target": float("inf"), "atr": distance / rules["stop_moves"], "sessions": 0, "charges": fee,
                        "last": bought_at, "high": bought_at, "cost": qty * bought_at + fee, "banked": 0.0, "sold": 0}
        fills.append({"symbol": symbol, "date": day, "side": "buy", "qty": qty, "price": bought_at, "charges": fee})
        outcomes[symbol] = ("filled", f"{qty} at {bought_at:.2f}")
    for symbol in list(held):
        p, found = held[symbol], bar(symbol)
        if found is None:
            continue
        open_, high, low, close = found
        p["sessions"] += 1
        if p["day"] != day and open_ <= p["stop"]:
            sell(symbol, p["qty"], open_, "sell", "gap below stop")
        elif low <= p["stop"]:
            sell(symbol, p["qty"], p["stop"], "sell", "stop")
        else:
            p["last"], p["high"] = close, max(p["high"], close)
    return cash, fills, trades, outcomes


def backtest(rules: dict, market, days: list, sectors: dict, config: dict) -> dict:
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    cash, held, orders, trades, curve, charges = float(start), {}, [], [], [], 0.0
    for day in days:
        def bar(symbol):
            s = market.stocks[symbol]
            i = s.index.get(day)
            return None if i is None else (s.open[i], s.high[i], s.low[i], s.close[i])

        for symbol in list(held):          # a stock that stopped trading is written off at its last price
            s = market.stocks[symbol]
            if day not in s.index and (day - s.date[bisect_left(s.date, day) - 1]).days > 30:
                p = held.pop(symbol)
                back = p["qty"] * p["last"]
                cash += back
                pnl = p["banked"] + back - p["cost"]
                trades.append({"symbol": symbol, "entry_day": p["day"], "exit_day": day, "qty": p["qty"] + p["sold"],
                               "entry": p["entry"], "exit": p["last"], "why": "stopped trading", "pnl": pnl})
        cash, fills, done, _ = advance(cash, held, orders, day, bar, sectors, rules, config)
        trades += done
        charges += sum(f["charges"] for f in fills)
        curve.append((day, cash + sum(p["qty"] * p["last"] for p in held.values())))
        orders = decide(market, day, held, rules)
    return {"trades": trades, "curve": curve, "start": start, "charges": charges}


def banked(store: Store, desk: str, symbol: str, p: dict) -> None:
    """Add to a stored holding what its buy cost and what has been sold from it, from the fills."""
    p.update(cost=0.0, banked=0.0, sold=0)
    for side, qty, price, fee in store.query("select side, qty, price, charges from paper_fills where desk = ? and symbol = ? "
                                             "and date >= ?", desk, symbol, p["day"]):
        if side == "buy":
            p["cost"] += qty * price + fee
        elif side == "sell_half":
            p["banked"] += qty * price - fee
            p["sold"] += qty


def sectors_of(store: Store) -> dict:
    return dict(store.query("select symbol, arg_max(sector, published_at) from sectors group by symbol"))


def run(store: Store, config: dict, now: datetime, market, data: dict, days: list, fresh: bool, say=print) -> None:
    """Fill what was waiting, apply the stops, then write orders for the next open."""
    from engine.strategies.patterns import Stock

    latest, cutoff = days[-1], utc(now)
    opens = time.fromisoformat(config["paper"]["market_opens_at"])
    sectors = sectors_of(store)
    for name, rules in config["strategies"]["curve"].items():
        state, held = broker.account(store, name, config), broker.positions(store, name)
        for symbol, p in held.items():
            broker.adjust_for_splits(store, symbol, p)
            banked(store, name, symbol, p)
            if symbol not in market.stocks and symbol in data:
                market.stocks[symbol] = Stock(data[symbol])
        for day in [d for d in days if state["last_day"] and d > state["last_day"]]:
            start = utc(datetime.combine(day, opens, IST))
            rows = store.query("select symbol, signal_day, created_at, side, close, stop, note from strategy_orders "
                               "where desk = ? and status = 'waiting' and signal_day < ? order by side desc, score desc, symbol",
                               name, day)
            orders, bad, news = [], flags.flagged(store, config, start), impact.Reader(store, start)
            for symbol, signal_day, created, side, close, stop, why in rows:
                if side == "buy" and symbol in bad:
                    finish(store, name, symbol, signal_day, "cancelled", f"red flag: {bad[symbol]}")
                elif side == "buy" and (against := news.blocks(symbol)):
                    finish(store, name, symbol, signal_day, "cancelled", against)
                elif created < start:
                    orders.append({"symbol": symbol, "side": side, "close": close, "stop": stop, "why": why, "signal_day": signal_day})
                elif side == "buy":            # a late sale waits for the next open instead
                    finish(store, name, symbol, signal_day, "cancelled", "written after that day's open")
            selling = news.sales(held, orders)
            orders = selling + [o for o in orders if o["symbol"] not in {s["symbol"] for s in selling}]
            state["cash"], fills, trades, outcomes = advance(state["cash"], held, orders, day,
                                                             lambda s: broker.bar(store, s, day, cutoff), sectors, rules, config)
            for order in orders:
                finish(store, name, order["symbol"], order["signal_day"], *outcomes.get(order["symbol"], ("cancelled", "not held")))
            for symbol, p in held.items():
                if "ref_day" not in p:
                    p["ref_day"], p["ref_close"] = day, broker.bar(store, symbol, day, cutoff)[3]
            store.put("paper_fills", [{"desk": name} | f for f in fills])
            store.put("paper_trades", [{"desk": name} | t for t in trades])
            for f in fills:
                say(f"  {name}: fake {f['side'].replace('_', ' ')} {f['qty']} {f['symbol']} at {f['price']:,.2f}")
            total = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
            state["peak"], state["last_day"] = max(state["peak"], total), day
            store.put("paper_equity", [{"desk": name, "date": day, "value": total}])
        state["last_day"] = state["last_day"] or latest
        state["started"] = state["started"] or now.astimezone(IST).date()
        store.query("delete from paper_positions where desk = ?", name)
        store.put("paper_positions", [{"desk": name, "symbol": s} | {k: p[k] for k in broker.POSITION[1:]} for s, p in held.items()])
        store.put("paper_accounts", [{"desk": name} | state])
        if not fresh:
            continue
        waiting = {r[0] for r in store.query("select symbol from strategy_orders where desk = ? and "
                                             "(status = 'waiting' or signal_day = ?)", name, latest)}
        bad, news = flags.flagged(store, config, cutoff), impact.Reader(store, cutoff)
        orders = [o for o in decide(market, latest, held, rules)
                  if o["symbol"] not in waiting and not (o["side"] == "buy" and (control.paused() or o["symbol"] in bad or news.blocks(o["symbol"])))]
        store.put("strategy_orders", [{"desk": name, "symbol": o["symbol"], "signal_day": latest, "created_at": cutoff,
                                       "side": o["side"], "close": o.get("close"), "stop": o.get("stop"), "target": None,
                                       "score": o.get("score"), "status": "waiting", "note": o.get("why", "")} for o in orders])
        if orders:
            say(f"  {name}: {len(orders)} order(s) written from {latest}")


def finish(store: Store, desk: str, symbol: str, signal_day, status: str, note: str) -> None:
    store.query("update strategy_orders set status = ?, note = ? where desk = ? and symbol = ? and signal_day = ?",
                status, note, desk, symbol, signal_day)
