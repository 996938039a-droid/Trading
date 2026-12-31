"""The owner's own fake account. Buys and sells are asked for in the app and filled here.

Forward only: a request fills at the first market open after it was made, never at a price
that was already known when it was made. Nothing reaches a broker.
"""

import json
from datetime import date, datetime, time
from pathlib import Path

from engine import control
from engine.backtest import simulate
from engine.backtest.costs import delivery
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc

from . import broker

GIVE_UP_SESSIONS = 5


def add(store: Store, rows: list[dict]) -> int:
    """Record new requests. One already recorded is left as it is."""
    known = {r[0] for r in store.query("select id from paper_requests")}
    fresh = []
    for row in rows:
        if str(row["id"]) in known or row.get("side") not in ("buy", "sell", "cancel"):
            continue
        made = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
        fresh.append({"id": str(row["id"]), "symbol": str(row["symbol"]).upper(), "side": row["side"], "qty": row.get("qty"),
                      "stop": row.get("stop"), "target": row.get("target"), "created_at": utc(made),
                      "status": "waiting", "note": ""})
    return store.put("paper_requests", fresh)


def from_file(store: Store, data_dir: Path) -> int:
    """Requests made in the app on this computer."""
    try:
        return add(store, json.loads((data_dir / "fake_orders.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        return 0


def settle(store: Store, config: dict, now: datetime, say=print) -> None:
    desk, costs, cutoff = config["paper"]["my_desk"], config["costs"], utc(now)
    swing, risk = config["rules"]["desks"]["swing"], config["rules"]["risk"]
    opens = time.fromisoformat(config["paper"]["market_opens_at"])
    slip = config["backtest"]["slippage_pct"] / 100
    trail = config["backtest"]["trailing_stop_atr_multiple"]
    state, held = broker.account(store, desk, config), broker.positions(store, desk)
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
        fee = delivery(p["qty"] * price, "sell", costs)["total"]
        state["cash"] += p["qty"] * price - fee
        pnl = p["qty"] * (price - p["entry"]) - fee - p["charges"]
        store.put("paper_fills", [{"desk": desk, "symbol": symbol, "date": day, "side": "sell", "qty": p["qty"],
                                   "price": price, "charges": fee}])
        store.put("paper_trades", [{"desk": desk, "symbol": symbol, "entry_day": p["day"], "exit_day": day,
                                    "qty": p["qty"], "entry": p["entry"], "exit": price, "why": why, "pnl": pnl}])
        say(f"  {desk}: fake sold {symbol} at {price:,.2f} ({why}), result Rs {pnl:+,.0f}")

    # cancellations act at once on anything asked for before them
    for key, symbol, made in store.query("select id, symbol, created_at from paper_requests where side = 'cancel' "
                                         "and status = 'waiting' order by created_at"):
        store.query("update paper_requests set status = 'cancelled', note = 'cancelled by you' where symbol = ? "
                    "and status = 'waiting' and side != 'cancel' and created_at <= ?", symbol, made)
        finish(key, "done")

    if state["last_day"]:
        new_days = [d for d in sessions if d > state["last_day"]]
    else:  # first use: start at the first open after the earliest request, even if a run was missed
        first = store.query("select min(created_at) from paper_requests where status = 'waiting'")[0][0]
        new_days = [d for d in sessions if first and utc(datetime.combine(d, opens, IST)) > first]
    for day in new_days:
        start = utc(datetime.combine(day, opens, IST))
        for key, symbol, side, qty, stop, target, made in store.query(
                "select id, symbol, side, qty, stop, target, created_at from paper_requests where status = 'waiting' "
                "and created_at < ? order by created_at, id", start):
            found = broker.bar(store, symbol, day, cutoff)
            if found is None:
                if sum(utc(datetime.combine(d, opens, IST)) > made for d in sessions if d <= day) >= GIVE_UP_SESSIONS:
                    finish(key, "cancelled", "no price for this stock")
                continue
            if side == "sell":
                if symbol in held:
                    sell(symbol, day, found[0], "you sold")
                    finish(key, "filled", f"at {found[0] * (1 - slip):.2f}")
                else:
                    finish(key, "cancelled", "not held")
                continue
            price = found[0] * (1 + slip)
            equity = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
            value = (qty or 0) * price
            fee = delivery(value, "buy", costs)["total"] if value else 0
            if control.paused():
                finish(key, "cancelled", "new buys are paused")
            elif symbol in held:
                finish(key, "cancelled", "already held")
            elif not qty:
                finish(key, "cancelled", "no quantity")
            elif value > equity * risk["max_position_pct"] / 100:
                finish(key, "cancelled", f"more than {risk['max_position_pct']}% of the account in one stock")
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
            if not p["stop"]:
                p["last"] = found[3]     # no automatic exit: held until you sell
                continue
            done = simulate.step(p, *found, p["day"] == day, swing["max_sessions"], trail)
            if done:
                sell(symbol, day, done[0], done[1])
        store.put("paper_equity", [{"desk": desk, "date": day,
                                    "value": state["cash"] + sum(p["qty"] * p["last"] for p in held.values())}])
    state["last_day"] = sessions[-1]
    store.query("delete from paper_positions where desk = ?", desk)
    store.put("paper_positions", [{"desk": desk, "symbol": s} | {k: p[k] for k in broker.POSITION[1:]} for s, p in held.items()])
    store.put("paper_accounts", [{"desk": desk} | state])
