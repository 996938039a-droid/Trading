"""A pretend broker. It reads stored daily prices and keeps a ledger. It cannot reach Zerodha.

Forward only: an order is written down before the market opens and can fill only at an open
that comes after it was written. Nothing is filled with hindsight.
"""

from datetime import date, datetime, time, timedelta

from engine.backtest import experiments, simulate
from engine import control
from engine.backtest.costs import delivery
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import flags, impact
from engine.screeners import screen
from engine.strategies import levels, lines

POSITION = ("symbol", "day", "ref_day", "ref_close", "qty", "entry", "stop", "first_stop", "target", "atr",
            "sessions", "charges", "last", "high")
PRICES = ("entry", "stop", "first_stop", "target", "atr", "last", "high")


def account(store: Store, desk: str, config: dict) -> dict:
    found = store.query("select cash, peak, halted_on, last_day, started from paper_accounts where desk = ?", desk)
    if found:
        return dict(zip(("cash", "peak", "halted_on", "last_day", "started"), found[0]))
    cash = float(config["rules"]["risk"]["starting_cash_per_desk"])
    return {"cash": cash, "peak": cash, "halted_on": None, "last_day": None, "started": None}


def positions(store: Store, desk: str) -> dict:
    rows = store.query(f"select {', '.join(POSITION)} from paper_positions where desk = ?", desk)
    return {r[0]: dict(zip(POSITION[1:], r[1:])) for r in rows}


def bar(store: Store, symbol: str, day: date, cutoff):
    found = store.query("select open, high, low, close from candles_day where symbol = ? and date = ? "
                        "and published_at <= ?", symbol, day, cutoff)
    return found[0] if found else None


def adjust_for_splits(store: Store, symbol: str, p: dict) -> None:
    """Kite rewrites old prices after a split or bonus; move the holding by the same factor."""
    found = store.query("select close from candles_day where symbol = ? and date = ?", symbol, p["ref_day"])
    if not found or abs(found[0][0] / p["ref_close"] - 1) <= 0.005:
        return
    factor = found[0][0] / p["ref_close"]
    for key in PRICES:
        p[key] *= factor
    p["qty"], p["ref_close"] = round(p["qty"] / factor), found[0][0]


def sessions_between(first: date, last: date, holidays: set) -> int:
    day, count = first, 0
    while day < last:
        day += timedelta(days=1)
        count += day.weekday() < 5 and str(day) not in holidays
    return count


def factor(store: Store, symbol: str, day: date, close: float) -> float:
    """How far stored prices have been rewritten (split or bonus) since an order was written."""
    found = store.query("select close from candles_day where symbol = ? and date = ?", symbol, day)
    ratio = found[0][0] / close if found else 1.0
    return ratio if abs(ratio - 1) > 0.005 else 1.0


def chart_position(found, levels_: tuple, scale: float, equity: float, risk: float, cash: float, config: dict) -> dict | None:
    """A buy through the chart entry, sized like the past test of chart levels."""
    entry_at, stop, target = (v * scale for v in levels_)
    open_ = found[0]
    entry = max(open_, entry_at) * (1 + config["backtest"]["slippage_pct"] / 100)
    if open_ > entry_at * 1.03 or entry <= stop:
        return None
    qty = min(int(equity * risk // (entry - stop)), int(equity * config["rules"]["risk"]["max_position_pct"] / 100 // entry))
    fee = delivery(qty * entry, "buy", config["costs"])["total"] if qty > 0 else 0
    if qty <= 0 or qty * entry + fee > cash:
        return None
    return {"qty": qty, "entry": entry, "stop": stop, "first_stop": stop, "target": target, "atr": entry - stop,
            "sessions": 0, "charges": fee, "last": entry, "high": entry}


def settle(store: Store, desk: str, config: dict, sessions: list[date], cutoff, variant: dict, say) -> None:
    """Play each new finished session: fill waiting orders at its open, then apply exits."""
    swing, costs = config["rules"]["desks"]["swing"], config["costs"]
    state, held = account(store, desk, config), positions(store, desk)
    opens_at = time.fromisoformat(config["paper"]["market_opens_at"])
    stop_atr = variant.get("stop_atr_multiple", swing["stop_atr_multiple"])
    target_r = variant.get("target_r", swing["target_r"])
    trail = variant.get("trailing_stop_atr_multiple", config["backtest"]["trailing_stop_atr_multiple"])
    max_sessions = variant.get("max_sessions", swing["max_sessions"])
    slip = config["backtest"]["slippage_pct"] / 100
    sectors = dict(store.query("select symbol, arg_max(sector, published_at) from sectors group by symbol"))
    for symbol, p in held.items():
        adjust_for_splits(store, symbol, p)

    def close_out(symbol, price, why, day):
        p = held.pop(symbol)
        charges = delivery(p["qty"] * price, "sell", costs)["total"]
        state["cash"] += p["qty"] * price - charges
        pnl = p["qty"] * (price - p["entry"]) - charges - p["charges"]
        store.put("paper_trades", [{"desk": desk, "symbol": symbol, "entry_day": p["day"], "exit_day": day,
                                    "qty": p["qty"], "entry": p["entry"], "exit": price, "why": why, "pnl": pnl}])
        store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": day, "side": "sell",
                                   "qty": p["qty"], "price": price, "charges": charges}])
        say(f"  {desk}: fake sold {symbol} at {price:,.2f} ({why}), result Rs {pnl:+,.0f}")

    for day in sessions:
        news = impact.Reader(store, utc(datetime.combine(day, opens_at, IST)))
        for symbol in list(held):              # a rated, very bad story sells at the open
            p, why, found = held[symbol], news.sell(symbol), bar(store, symbol, day, cutoff)
            if why and found and p["day"] < day:
                close_out(symbol, found[0] * (1 - slip), why, day)
        equity = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
        orders = store.query("select symbol, signal_day, created_at, close, atr, note from paper_orders where desk = ? "
                             "and status = 'waiting' and signal_day < ? order by score desc, symbol", desk, day)
        for symbol, signal_day, created, close, atr, mood in orders:
            def finish(status, note=""):
                store.query("update paper_orders set status = ?, note = ? where desk = ? and symbol = ? and signal_day = ?",
                            status, note, desk, symbol, signal_day)

            found = bar(store, symbol, day, cutoff)
            risk = swing["risk_per_trade_pct"] / 100
            if mood == "down":
                risk *= config["rules"]["regime"]["effects"]["down"]["risk_multiplier"]
            chart = store.query("select entry, stop, target from paper_levels where desk = ? and symbol = ? "
                                "and signal_day = ?", desk, symbol, signal_day)
            bad = flags.flagged(store, config, utc(datetime.combine(day, opens_at, IST)))
            if symbol in bad and created < utc(datetime.combine(day, opens_at, IST)):
                finish("cancelled", f"red flag: {bad[symbol]}")
                continue
            if created < utc(datetime.combine(day, opens_at, IST)) and (against := news.blocks(symbol)):
                finish("cancelled", against)
                continue
            if chart:
                if created >= utc(datetime.combine(day, opens_at, IST)):
                    continue
                waited = sessions_between(signal_day, day, set(config["data"]["holidays"]))
                if state["halted_on"]:
                    finish("cancelled", "desk halted")
                elif found is not None and symbol not in held and len(held) < swing["max_open_positions"] \
                        and found[1] >= chart[0][0] * factor(store, symbol, signal_day, close):
                    new = chart_position(found, chart[0], factor(store, symbol, signal_day, close), equity, risk,
                                         state["cash"], config)
                    sector = sectors.get(symbol)
                    in_sector = sum(p["qty"] * p["last"] for s, p in held.items() if sector and sectors.get(s) == sector)
                    if new is None:
                        finish("cancelled", "jumped past the entry, or not affordable")
                    elif sector and in_sector + new["qty"] * new["entry"] > equity * config["rules"]["risk"]["max_sector_pct"] / 100:
                        finish("cancelled", f"sector limit ({sector})")
                    else:
                        state["cash"] -= new["qty"] * new["entry"] + new["charges"]
                        held[symbol] = new | {"day": day, "ref_day": signal_day, "ref_close": close * factor(store, symbol, signal_day, close)}
                        finish("filled", f"{new['qty']} at {new['entry']:.2f}")
                        store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": day, "side": "buy",
                                                   "qty": new["qty"], "price": new["entry"], "charges": new["charges"]}])
                        say(f"  {desk}: fake bought {new['qty']} {symbol} at {new['entry']:,.2f}")
                elif waited >= config["strategies"]["levels"]["valid_sessions"]:
                    finish("cancelled", "the entry price was not reached")
            elif created >= utc(datetime.combine(day, opens_at, IST)):
                finish("cancelled", "written after that day's open")
            elif state["halted_on"]:
                finish("cancelled", "desk halted")
            elif found is None:
                finish("cancelled", "no price that day")
            elif symbol in held or len(held) >= swing["max_open_positions"]:
                finish("cancelled", "already held or no free slot")
            else:
                new = simulate.open_position({"close": close, "atr": atr}, found[0], equity, risk, state["cash"],
                                             config, stop_atr, target_r)
                sector = sectors.get(symbol)
                in_sector = sum(p["qty"] * p["last"] for s, p in held.items() if sector and sectors.get(s) == sector)
                if new is None:
                    finish("cancelled", "opened below the stop, or not affordable")
                elif sector and in_sector + new["qty"] * new["entry"] > equity * config["rules"]["risk"]["max_sector_pct"] / 100:
                    finish("cancelled", f"sector limit ({sector})")
                else:
                    state["cash"] -= new["qty"] * new["entry"] + new["charges"]
                    held[symbol] = new | {"day": day, "ref_day": signal_day, "ref_close": close}
                    finish("filled", f"{new['qty']} at {new['entry']:.2f}")
                    store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": day, "side": "buy",
                                               "qty": new["qty"], "price": new["entry"], "charges": new["charges"]}])
                    say(f"  {desk}: fake bought {new['qty']} {symbol} at {new['entry']:,.2f}")
        for symbol in list(held):
            p, found = held[symbol], bar(store, symbol, day, cutoff)
            if found is None or day < p["day"]:
                continue
            done = simulate.step(p, *found, p["day"] == day, max_sessions, trail)
            if done:
                close_out(symbol, done[0] * (1 - slip), done[1], day)
        total = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
        state["peak"] = max(state["peak"], total)
        if not state["halted_on"] and 100 * (1 - total / state["peak"]) >= swing["halt"]["drawdown_pct"]:
            state["halted_on"] = day
            say(f"  {desk}: HALTED, down {swing['halt']['drawdown_pct']}% from its high. No new buys.")
        store.put("paper_equity", [{"desk": desk, "date": day, "value": total}])
        state["last_day"] = day

    store.query("delete from paper_positions where desk = ?", desk)
    store.put("paper_positions", [{"desk": desk, "symbol": s} | {k: p[k] for k in POSITION[1:]} for s, p in held.items()])
    store.put("paper_accounts", [{"desk": desk} | state])


def previous_session(today: date, holidays: set) -> date:
    day = today - timedelta(days=1)
    while day.weekday() >= 5 or str(day) in holidays:
        day -= timedelta(days=1)
    return day


def forecasts(store: Store, config: dict, cutoff, mood, say) -> None:
    """Note the simulator's view of each waiting order, so it can be checked against what happens."""
    from engine.simulate import engine as simulator

    waiting = store.query("select desk, symbol, signal_day, close, atr from paper_orders where status = 'waiting' and "
                          "(desk, symbol, signal_day) not in (select (desk, symbol, signal_day) from paper_forecasts)")
    if not waiting or not mood:
        return
    sim = simulator.Simulator(store, config, cutoff)
    rows = []
    for desk, symbol, signal_day, close, atr in waiting:
        qty = simulator.quantity(config, close, atr, mood)
        found = sim.run(symbol, mood, close, atr, qty, config["paper"]["desks"][desk])
        if found["variants"]:
            base = found["variants"]["same_mood"]
            rows.append({"desk": desk, "symbol": symbol, "signal_day": signal_day, "p_target": base["p_target"],
                         "p_stop": base["p_stop"], "ev": base["ev"], "passed": found["passes"]})
    store.put("paper_forecasts", rows)
    say(f"  simulator: {sum(r['passed'] for r in rows)} of {len(rows)} waiting orders pass")


def run(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    """Settle what has happened, then write today's orders. Returns the account summary."""
    cutoff = utc(now)
    market, results = screen.scan(store, config, "swing", now)
    if market.benchmark not in market.bars:
        raise ValueError("no Nifty prices stored")
    days = market.bars[market.benchmark]["date"]
    latest, mood = days[-1], market.shared()["regime"]
    picks = [{"symbol": r.symbol, "close": r.facts["close"], "atr": r.facts["atr"], "score": r.total,
              "strength": r.facts["strength_percentile"], "median_value": 0, "kind": ""}
             for r in results if r.status == "signal"]
    opens_at = time.fromisoformat(config["paper"]["market_opens_at"])
    for desk, variant in config["paper"]["desks"].items():
        state = account(store, desk, config)
        new_days = [d for d in days if state["last_day"] and d > state["last_day"]]
        settle(store, desk, config, new_days, cutoff, variant, say)
        state = account(store, desk, config)
        state["last_day"] = state["last_day"] or latest
        state["started"] = state["started"] or now.astimezone(IST).date()
        store.put("paper_accounts", [{"desk": desk} | state])
        chosen = experiments.keep({latest: picks}, {latest: mood}, variant).get(latest, [])
        if state["halted_on"] or control.paused():
            chosen = []
        if latest < previous_session(now.astimezone(IST).date(), set(config["data"]["holidays"])):
            chosen = []  # old prices: yesterday's session is not stored, so no new orders
        # an order can only be written once for a signal day
        known = {r[0] for r in store.query("select symbol from paper_orders where desk = ? and signal_day = ?", desk, latest)}
        fresh = [p for p in chosen if p["symbol"] not in known and p["symbol"] not in positions(store, desk)]
        if variant.get("chart_levels"):
            rules, found = config["strategies"]["levels"], {}
            queued = {r[0] for r in store.query("select symbol from paper_orders where desk = ? and status = 'waiting'", desk)}
            fresh = [p for p in fresh if p["symbol"] not in queued]     # one waiting buy per stock (as tested)
            if variant.get("skip_above_envelope"):
                pct = config["strategies"]["bands"]["envelope_pct"]
                stretched = [p for p in fresh if (band := lines.bands(market.bars[p["symbol"]]["close"], "envelope", pct))
                             and market.bars[p["symbol"]]["close"][-1] > band[2]]
                # kept as cancelled orders, so the trade log follows what they did anyway
                store.put("paper_orders", [{"desk": desk, "symbol": p["symbol"], "signal_day": latest, "created_at": cutoff,
                                            "close": p["close"], "atr": p["atr"], "score": p["score"], "status": "cancelled",
                                            "note": "above the top envelope line"} for p in stretched])
                fresh = [p for p in fresh if p not in stretched]
            for p in fresh:
                b = market.bars[p["symbol"]]
                if got := levels.levels(b["high"], b["low"], b["close"], len(b["close"]) - 1, p["atr"], rules):
                    found[p["symbol"]] = got
            fresh = [p for p in fresh if p["symbol"] in found]      # no readable chart, no order (as tested)
            store.put("paper_levels", [{"desk": desk, "symbol": s, "signal_day": latest, "entry": v["entry"],
                                        "stop": v["stop"], "target": v["target"]} for s, v in found.items()])
        store.put("paper_orders", [{"desk": desk, "symbol": p["symbol"], "signal_day": latest, "created_at": cutoff,
                                    "close": p["close"], "atr": p["atr"], "score": p["score"], "status": "waiting",
                                    "note": mood} for p in fresh])
        for p in fresh:
            say(f"  {desk}: order written for {p['symbol']} (signal from {latest})")
    forecasts(store, config, cutoff, mood, say)
    today = now.astimezone(IST)
    if today.date() > latest and today.time() >= opens_at and today.weekday() < 5:
        say("  note: written after today's open, so these orders cannot fill today")
    return summary(store, config, mood, latest)


def accounts(config: dict) -> list[str]:
    """The automatic desks, the chart-pattern strategies and the owner's own, which stays last."""
    return [*config["paper"]["desks"], *config["strategies"]["daily"], *config["strategies"]["monthly"],
            *config["strategies"]["curve"], config["paper"]["my_desk"]]


def reconcile(store: Store, config: dict) -> list[str]:
    """Cash must equal the starting money less every fake buy, plus every fake sale, charges included."""
    problems = []
    for desk in accounts(config):
        flow = store.query("select coalesce(sum(case when side = 'buy' then -(qty * price + charges) "
                           "else qty * price - charges end), 0) from paper_fills where desk = ?", desk)[0][0]
        expected = config["rules"]["risk"]["starting_cash_per_desk"] + flow
        cash = account(store, desk, config)["cash"]
        if abs(cash - expected) > 0.01:
            problems.append(f"{desk}: cash is Rs {cash:,.2f} but the ledger says Rs {expected:,.2f}")
        bought = {r[0] for r in store.query("select symbol from paper_fills where desk = ? group by symbol "
                                            "having count(*) filter (side = 'buy') > count(*) filter (side = 'sell')", desk)}
        held = set(positions(store, desk))
        if bought != held:
            problems.append(f"{desk}: holdings {sorted(held)} do not match the ledger {sorted(bought)}")
    return problems


def summary(store: Store, config: dict, mood, latest) -> list[str]:
    lines = [f"Fake money, prices up to {latest}. Market mood: {mood or 'unknown'}.",
             f"{'account':<10}{'value':>12}{'change':>9}{'cash':>12}{'holdings':>10}{'waiting':>9}{'closed':>8}"]
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    for desk in config["paper"]["desks"]:
        state, held = account(store, desk, config), positions(store, desk)
        total = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
        waiting = store.query("select count(*) from paper_orders where desk = ? and status = 'waiting'", desk)[0][0]
        closed = store.query("select count(*) from paper_trades where desk = ?", desk)[0][0]
        lines.append(f"{desk:<10}{total:>12,.0f}{100 * (total / start - 1):>+8.1f}%{state['cash']:>12,.0f}"
                     f"{len(held):>10}{waiting:>9}{closed:>8}" + ("  HALTED" if state["halted_on"] else ""))
        for symbol, p in held.items():
            lines.append(f"    {symbol}: {p['qty']} bought at {p['entry']:,.2f}, now {p['last']:,.2f}, stop {p['stop']:,.2f}")
    return lines


def charges_paid(store: Store, desk: str) -> float:
    """Every charge this account has paid, on buys and on sells."""
    return store.query("select coalesce(sum(charges), 0) from paper_fills where desk = ?", desk)[0][0]
