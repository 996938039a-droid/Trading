"""The owner's own fake account. Buys and sells are asked for in the app and filled here.

Forward only: a request fills at the first market open after it was made, never at a price
that was already known when it was made. Nothing reaches a broker.
"""

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from engine import control
from engine.backtest import simulate
from engine.backtest.costs import delivery, intraday as intraday_costs
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc

from . import broker

GIVE_UP_SESSIONS = 5
TERMS = {"intraday": "Intraday", "swing": "Swing", "long": "Long term"}


def add(store: Store, rows: list[dict]) -> int:
    """Record new requests. One already recorded is left as it is."""
    known = {r[0] for r in store.query("select id from paper_requests")}
    fresh = []
    for row in rows:
        if str(row["id"]) in known or row.get("side") not in ("buy", "sell", "cancel", "update", "chart"):
            continue
        made = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
        fresh.append({"id": str(row["id"]), "symbol": str(row["symbol"]).upper(), "side": row["side"], "qty": row.get("qty"),
                      "stop": row.get("stop"), "target": row.get("target"), "created_at": utc(made),
                      "status": "waiting", "note": ""})
        if row["side"] == "buy" and row.get("entry") and row.get("trigger_when") in ("above", "below"):
            days = row.get("valid_days")
            store.put("paper_triggers", [{"id": str(row["id"]), "entry": row["entry"], "trigger_when": row["trigger_when"],
                                          "valid_days": 5 if days is None else days}])
        if row["side"] in ("buy", "update") and row.get("term") in TERMS:
            store.put("paper_terms", [{"id": str(row["id"]), "term": row["term"]}])
    return store.put("paper_requests", fresh)


def keep_or_not(store: Store, held: dict) -> list[str]:
    """"Keep overnight" and its reverse: an update that names a trade type and no stop changes the holding's type."""
    done = []
    for key, symbol, term in store.query("select r.id, r.symbol, t.term from paper_requests r join paper_terms t on t.id = r.id "
                                         "where r.status = 'waiting' and r.side = 'update' and r.stop is null "
                                         "order by r.created_at"):
        bought = store.query("select id from paper_requests where symbol = ? and side = 'buy' and status = 'filled' "
                             "order by created_at desc limit 1", symbol)
        if symbol not in held or not bought:
            store.query("update paper_requests set status = 'cancelled', note = 'not held' where id = ?", key)
            continue
        changed = term_of(store, symbol) != term
        store.put("paper_terms", [{"id": bought[0][0], "term": term}])
        note = "not sold at 3:10 now" if term != "intraday" else "sold at 3:10 again"
        store.query("update paper_requests set status = 'done', note = ? where id = ?", note, key)
        if changed:                              # a second tap says nothing twice
            done.append(f"{symbol}: {note}.")
    return done


def charge_kind(bought: date, sold: date):
    """Bought and sold the same day is an intraday trade to the broker, whatever it was called. Else delivery."""
    return intraday_costs if bought == sold else delivery


def restate_charges(store: Store, config: dict) -> int:
    """Correct finished same-day trades that were charged at delivery rates, and the cash they took."""
    desk, costs, changed = config["paper"]["my_desk"], config["costs"], 0
    for symbol, day, qty, entry, price in store.query("select symbol, entry_day, qty, entry, exit from paper_trades "
                                                      "where desk = ? and entry_day = exit_day", desk):
        old = dict(store.query("select side, charges from paper_fills where desk = ? and symbol = ? and date = ?", desk, symbol, day))
        new = {"buy": intraday_costs(qty * entry, "buy", costs)["total"], "sell": intraday_costs(qty * price, "sell", costs)["total"]}
        if set(old) != set(new) or all(abs(old[s] - new[s]) < 0.005 for s in new):
            continue
        back = sum(old.values()) - sum(new.values())
        for side, fee in new.items():
            store.query("update paper_fills set charges = ? where desk = ? and symbol = ? and date = ? and side = ?",
                        fee, desk, symbol, day, side)
        store.query("update paper_trades set pnl = pnl + ? where desk = ? and symbol = ? and entry_day = ? and exit_day = ?",
                    back, desk, symbol, day, day)
        store.query("update paper_accounts set cash = cash + ? where desk = ?", back, desk)
        store.query("update paper_equity set value = value + ? where desk = ? and date >= ?", back, desk, day)
        changed += 1
    return changed


def term_of(store: Store, symbol: str) -> str | None:
    """The kind of trade behind your latest filled buy of this stock, if one was chosen."""
    found = store.query("select t.term, g.valid_days from paper_requests r left join paper_terms t on t.id = r.id "
                        "left join paper_triggers g on g.id = r.id where r.symbol = ? and r.side = 'buy' "
                        "and r.status = 'filled' order by r.created_at desc limit 1", symbol)
    if not found:
        return None
    term, days = found[0]
    return term or (None if days is None else "intraday" if days == 0 else "swing")


def label(store: Store, config: dict, desk: str, symbol: str) -> str:
    """What to call a holding's trade on screens and in alerts."""
    if desk == config["paper"]["my_desk"]:
        return TERMS.get(term_of(store, symbol), "Own buy")
    return TERMS.get((config["strategies"]["daily"] | config["strategies"]["monthly"] | config["strategies"]["curve"]).get(desk, {}).get("term"), "Swing")


def sessions_since(made: datetime, today: date, holidays: set) -> int:
    """Trading days after the day a request was made, up to and including today."""
    day, count = made.replace(tzinfo=timezone.utc).astimezone(IST).date(), 0
    while day < today:
        day += timedelta(days=1)
        count += day.weekday() < 5 and str(day) not in holidays
    return count


def from_file(store: Store, data_dir: Path) -> int:
    """Requests made in the app on this computer."""
    try:
        return add(store, json.loads((data_dir / "fake_orders.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        return 0


def cancel(store: Store) -> int:
    """Cancellations act at once on anything asked for before them."""
    found = store.query("select id, symbol, created_at from paper_requests where side = 'cancel' "
                        "and status = 'waiting' order by created_at")
    for key, symbol, made in found:
        store.query("update paper_requests set status = 'cancelled', note = 'cancelled by you' where symbol = ? "
                    "and status = 'waiting' and side != 'cancel' and created_at <= ?", symbol, made)
        store.query("update paper_requests set status = 'done', note = '' where id = ?", key)
    return len(found)


def settle(store: Store, config: dict, now: datetime, say=print) -> None:
    desk, costs, cutoff = config["paper"]["my_desk"], config["costs"], utc(now)
    swing = config["rules"]["desks"]["swing"]
    opens = time.fromisoformat(config["paper"]["market_opens_at"])
    slip = config["backtest"]["slippage_pct"] / 100
    restate_charges(store, config)
    state, held = broker.account(store, desk, config), broker.positions(store, desk)
    keep_or_not(store, held)
    for symbol, p in held.items():
        broker.adjust_for_splits(store, symbol, p)
    name = config["universe"]["indices"][0].split(":", 1)[1]
    sessions = [r[0] for r in store.query("select date from candles_day where symbol = ? and published_at <= ? "
                                          "order by date", name, cutoff)]
    if not sessions:
        return
    state["started"] = state["started"] or now.astimezone(IST).date()

    def finish(key, status, note=""):
        store.query("update paper_requests set status = ?, note = ? where id = ?", status, note, key)

    def sell(symbol, day, price, why):
        p = held.pop(symbol)
        price *= 1 - slip
        kind = charge_kind(p["day"], day)
        fee = kind(p["qty"] * price, "sell", costs)["total"]
        bought = kind(p["qty"] * p["entry"], "buy", costs)["total"]    # the buy's rate is known only now
        state["cash"] += p["qty"] * price - fee + p["charges"] - bought
        pnl = p["qty"] * (price - p["entry"]) - fee - bought
        store.query("update paper_fills set charges = ? where desk = ? and symbol = ? and date = ? and side = 'buy'",
                    bought, desk, symbol, p["day"])
        store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": day, "side": "sell", "qty": p["qty"],
                                   "price": price, "charges": fee}])
        store.put("paper_trades", [{"desk": desk, "symbol": symbol, "entry_day": p["day"], "exit_day": day,
                                    "qty": p["qty"], "entry": p["entry"], "exit": price, "why": why, "pnl": pnl}])
        say(f"  {desk}: fake sold {symbol} at {price:,.2f} ({why}), result Rs {pnl:+,.0f}")

    cancel(store)

    if state["last_day"]:
        new_days = [d for d in sessions if d > state["last_day"]]
    else:  # first use: start at the first open after the earliest request, even if a run was missed
        first = store.query("select min(created_at) from paper_requests where status = 'waiting'")[0][0]
        new_days = [d for d in sessions if first and utc(datetime.combine(d, opens, IST)) > first]
    for day in new_days:
        start = utc(datetime.combine(day, opens, IST))
        for key, symbol, side, qty, stop, target, made in store.query(
                "select id, symbol, side, qty, stop, target, created_at from paper_requests where status = 'waiting' "
                "and side in ('buy', 'sell', 'update') and id not in (select id from paper_triggers) "
                "and created_at < ? order by created_at, id", start):
            found = broker.bar(store, symbol, day, cutoff)
            if found is None:
                if sum(utc(datetime.combine(d, opens, IST)) > made for d in sessions if d <= day) >= GIVE_UP_SESSIONS:
                    finish(key, "cancelled", "no price for this stock")
                continue
            if side == "update":
                if symbol in held and stop and target:
                    held[symbol] |= {"stop": stop, "first_stop": stop, "target": target}
                    finish(key, "done", f"stop {stop:.2f}, target {target:.2f}")
                else:
                    finish(key, "cancelled", "not held")
                continue
            if side == "sell":
                if symbol in held:
                    sell(symbol, day, found[0], "you sold")
                    finish(key, "filled", f"at {found[0] * (1 - slip):.2f}")
                else:
                    finish(key, "cancelled", "not held")
                continue
            price = found[0] * (1 + slip)
            value = (qty or 0) * price
            fee = delivery(value, "buy", costs)["total"] if value else 0
            if control.paused():
                finish(key, "cancelled", "new buys are paused")
            elif symbol in held:
                finish(key, "cancelled", "already held")
            elif not qty:
                finish(key, "cancelled", "no quantity")
            elif value + fee > state["cash"]:
                finish(key, "cancelled", "not enough fake cash")
            elif len(held) >= swing["max_open_positions"]:
                finish(key, "cancelled", "no free slot")
            elif stop and found[0] <= stop:
                finish(key, "cancelled", "opened below your stop")
            else:
                state["cash"] -= value + fee
                held[symbol] = {"day": day, "ref_day": day, "ref_close": found[3], "qty": qty, "entry": price,
                                "stop": stop or 0.0, "first_stop": stop or 0.0, "target": target or float("inf"),
                                "atr": (price - stop) / swing["stop_atr_multiple"] if stop else 0.0,
                                "sessions": 0, "charges": fee, "last": price, "high": price}
                store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": day, "side": "buy", "qty": qty,
                                           "price": price, "charges": fee}])
                finish(key, "filled", f"{qty} at {price:.2f}")
                say(f"  {desk}: fake bought {qty} {symbol} at {price:,.2f}")
        for symbol in list(held):
            p, found = held[symbol], broker.bar(store, symbol, day, cutoff)
            if found is None or day < p["day"]:
                continue
            if store.query("select count(*) from paper_requests where symbol = ? and side in ('buy', 'update') "
                                               "and note like 'live%' and created_at >= ? and created_at < ?", symbol,
                                               utc(datetime.combine(day, opens, IST)),
                                               utc(datetime.combine(day, time.max, IST)))[0][0]:
                p["last"], p["sessions"] = found[3], p["sessions"] + 1
                continue
            if not p["stop"]:
                p["last"] = found[3]     # no automatic exit: held until you sell
                continue
            done = simulate.step(p, *found, p["day"] == day, swing["max_sessions"], 0)   # your numbers, not trailed
            if done:
                sell(symbol, day, done[0], done[1])
        store.put("paper_equity", [{"desk": desk, "date": day,
                                    "value": state["cash"] + sum(p["qty"] * p["last"] for p in held.values())}])
    state["last_day"] = sessions[-1]
    store.query("delete from paper_positions where desk = ?", desk)
    store.put("paper_positions", [{"desk": desk, "symbol": s} | {k: p[k] for k in broker.POSITION[1:]} for s, p in held.items()])
    store.put("paper_accounts", [{"desk": desk} | state])


def tick(store: Store, config: dict, quotes: dict, now: datetime, say=print) -> list[str]:
    """Market hours: fill your fake buys and sells at the live price, and act on your stops and targets.

    `quotes` is {symbol: {"last", "open", "high", "low"}} for today. Returns what happened, in words.
    Requests made before today's open wait for the morning run, which fills them at the open.
    """
    desk, costs = config["paper"]["my_desk"], config["costs"]
    swing = config["rules"]["desks"]["swing"]
    slip = config["backtest"]["slippage_pct"] / 100
    today = now.astimezone(IST).date()
    opened = utc(datetime.combine(today, time.fromisoformat(config["paper"]["market_opens_at"]), IST))
    restate_charges(store, config)
    state, held = broker.account(store, desk, config), broker.positions(store, desk)
    state["started"] = state["started"] or today
    state["last_day"] = state["last_day"] or broker.previous_session(today, set(config["data"]["holidays"]))
    for symbol, p in held.items():
        broker.adjust_for_splits(store, symbol, p)
    done, changed = [], False

    def finish(key, status, note=""):
        store.query("update paper_requests set status = ?, note = ? where id = ?", status, note, key)

    def watched_live(symbol):
        """Bought or changed by the live loop today: earlier prices of the day do not apply to it."""
        return store.query("select count(*) from paper_requests where symbol = ? and side in ('buy', 'update') "
                           "and note like 'live%' and created_at >= ?", symbol, opened)[0][0] > 0

    def sell(symbol, price, why):
        p = held.pop(symbol)
        price *= 1 - slip
        kind = charge_kind(p["day"], today)
        fee = kind(p["qty"] * price, "sell", costs)["total"]
        bought = kind(p["qty"] * p["entry"], "buy", costs)["total"]    # the buy's rate is known only now
        state["cash"] += p["qty"] * price - fee + p["charges"] - bought
        pnl = p["qty"] * (price - p["entry"]) - fee - bought
        store.query("update paper_fills set charges = ? where desk = ? and symbol = ? and date = ? and side = 'buy'",
                    bought, desk, symbol, p["day"])
        store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": today, "side": "sell", "qty": p["qty"],
                                   "price": price, "charges": fee}])
        store.put("paper_trades", [{"desk": desk, "symbol": symbol, "entry_day": p["day"], "exit_day": today,
                                    "qty": p["qty"], "entry": p["entry"], "exit": price, "why": why, "pnl": pnl}])
        done.append(f"[{label(store, config, desk, symbol)}] Fake sold {p['qty']} {symbol} at {price:,.2f} ({why}), result Rs {pnl:+,.0f}.")

    # stops and targets first: a price already reached counts before anything asked for now
    for symbol in list(held):
        p, q = held[symbol], quotes.get(symbol)
        if not q:
            continue
        p["last"], changed = q["last"], True
        if not p["stop"]:
            continue
        older = p["day"] < today and not watched_live(symbol)   # an untouched holding was exposed to the whole day
        if (q["low"] if older else q["last"]) <= p["stop"]:
            sell(symbol, min(p["stop"], q["open"] if older else q["last"]), "stop")
        elif q["last"] >= p["target"]:
            sell(symbol, q["last"], "target")

    cancel(store)
    done += keep_or_not(store, held)          # before the 3:10 sale, so a late tap still counts
    holidays = set(config["data"]["holidays"])
    exit_at = time.fromisoformat(config["rules"]["desks"]["intraday"]["exit_at"])
    # intraday buys are sold the same day, or at the first price seen afterwards
    for symbol in list(held):
        q = quotes.get(symbol)
        due = held[symbol]["day"] < today or now.astimezone(IST).time() >= exit_at
        if q and due and term_of(store, symbol) == "intraday":
            sell(symbol, q["last"], "end of day")
            changed = True

    for key, symbol, side, qty, stop, target, made, entry_at, when, valid in store.query(
            "select r.id, symbol, side, qty, stop, target, created_at, entry, trigger_when, valid_days "
            "from paper_requests r left join paper_triggers t on t.id = r.id where status = 'waiting' "
            "and side in ('buy', 'sell', 'update') and created_at <= ? order by created_at, r.id", utc(now)):
        chosen = store.query("select term from paper_terms where id = ?", key)
        intraday = valid == 0 or bool(chosen) and chosen[0][0] == "intraday"
        if entry_at:
            if sessions_since(made, today, holidays) > valid:
                finish(key, "cancelled", "your entry price was not reached in time")
                changed = True
                continue
        elif made < opened:
            continue          # made before today's open: the morning run fills it at the open
        q = quotes.get(symbol)
        if not q:
            continue
        if entry_at:
            reached = q["last"] >= entry_at if when == "above" else q["last"] <= entry_at
            # a jump far past a breakout level is not chased
            if not reached or (when == "above" and q["last"] > entry_at * 1.01):
                continue
            if intraday and now.astimezone(IST).time() >= time.fromisoformat(config["rules"]["desks"]["intraday"]["no_entry_after"]):
                finish(key, "cancelled", "too late in the day for an intraday buy")
                changed = True
                continue
        changed = True
        if side == "update":
            if symbol not in held or not stop or not target:
                finish(key, "cancelled", "not held")
            elif not stop < q["last"] < target:
                finish(key, "cancelled", "the stop must be below the price now and the target above it")
                done.append(f"{symbol}: stop and target not changed, the price is {q['last']:,.2f}.")
            else:
                held[symbol] |= {"stop": stop, "first_stop": stop, "target": target}
                finish(key, "done", f"live, stop {stop:.2f}, target {target:.2f}")
                done.append(f"{symbol}: stop {stop:,.2f} and target {target:,.2f} now apply.")
            continue
        if side == "sell":
            if symbol in held:
                sell(symbol, q["last"], "you sold")
                finish(key, "filled", f"at {q['last'] * (1 - slip):.2f}")
            else:
                finish(key, "cancelled", "not held")
            continue
        price = q["last"] * (1 + slip)
        value = (qty or 0) * price
        fee = (intraday_costs if intraday else delivery)(value, "buy", costs)["total"] if value else 0
        close = store.query("select date, close from candles_day where symbol = ? and date < ? order by date desc limit 1",
                            symbol, today)
        traded = store.query("select count(*) from paper_fills where desk = ? and symbol = ? and date = ?",
                             desk, symbol, today)[0][0]
        if control.paused():
            refused = "new buys are paused"
        elif symbol in held:
            refused = "already held"
        elif traded:
            refused = "already traded today"
        elif not qty:
            refused = "no quantity"
        elif not close:
            refused = "no stored prices for this stock"
        elif value + fee > state["cash"]:
            refused = "not enough fake cash"
        elif len(held) >= swing["max_open_positions"]:
            refused = "no free slot"
        elif stop and q["last"] <= stop:
            refused = "already below your stop"
        else:
            refused = None
        if refused:
            finish(key, "cancelled", refused)
            done.append(f"Fake buy of {symbol} not done: {refused}.")
            continue
        state["cash"] -= value + fee
        held[symbol] = {"day": today, "ref_day": close[0][0], "ref_close": close[0][1], "qty": qty, "entry": price,
                        "stop": stop or 0.0, "first_stop": stop or 0.0, "target": target or float("inf"),
                        "atr": (price - stop) / swing["stop_atr_multiple"] if stop else 0.0,
                        "sessions": 0, "charges": fee, "last": q["last"], "high": price}
        store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": today, "side": "buy", "qty": qty,
                                   "price": price, "charges": fee}])
        finish(key, "filled", f"live{' intraday,' if intraday else ','} {qty} at {price:.2f}")
        done.append(f"[{label(store, config, desk, symbol)}] Fake bought {qty} {symbol} at {price:,.2f}.")

    if changed:
        store.query("delete from paper_positions where desk = ?", desk)
        store.put("paper_positions", [{"desk": desk, "symbol": s} | {k: p[k] for k in broker.POSITION[1:]} for s, p in held.items()])
        store.put("paper_accounts", [{"desk": desk} | state])
    for line in done:
        say(f"  {line}")
    return done
