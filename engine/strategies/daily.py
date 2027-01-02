"""Runs the swing and long-term strategies, on past prices and forward with fake money.

Both use the same `decide` and `advance`, so what is tested is what is traded.
"""

import json
import random
from bisect import bisect_left
from datetime import date, datetime, time, timedelta
from math import floor
from pathlib import Path

from engine import control
from engine.backtest import report, signals, simulate
from engine.backtest.costs import delivery
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import flags, impact
from engine.paper import broker

from . import curve, monthly as momentum
from .patterns import SETUPS, Stock, exit_signal


def unbroken(data: dict, rise_pct: float) -> dict:
    """Cut a stock's candles where the close more than doubles in a session: two share histories were joined.

    Each piece counts as its own stock and the newest keeps the name. Falls are never cut, because real
    crashes look the same as unadjusted demergers and leaving them out would flatter the results.
    """
    out = {}
    for symbol, bars in data.items():
        close = bars["close"]
        cuts = [i for i in range(1, len(close)) if close[i] > close[i - 1] * (1 + rise_pct / 100)]
        edges = [0, *cuts, len(close)]
        for n, (a, b) in enumerate(zip(edges, edges[1:]), 1):
            name = symbol if b == len(close) else f"{symbol}#{n}"
            out[name] = {field: values[a:b] for field, values in bars.items()} if cuts else bars
    return out


class Market:
    """Prices plus what each day allows: the pool of its month, strength ranks and the Nifty filter."""

    def __init__(self, data: dict, benchmark: dict, config: dict, days: list):
        common = config["strategies"]["common"]
        self.benchmark, self.days, self.common = benchmark, days, common
        self.pools = signals.monthly_pools(data, days, config["universe"]["pools"]["swing"],
                                           config["universe"]["min_sessions_to_rank"]) if days else {}
        members = {s for chosen in self.pools.values() for s in chosen}
        self.stocks = {s: Stock(data[s]) for s in members}
        self.nifty_average = signals.ind.sma_all(benchmark["close"], common["market_filter_sma"])
        self.nifty_index = {d: i for i, d in enumerate(benchmark["date"])}
        self._strength = {}

    def open_for_buys(self, day) -> bool:
        i = self.nifty_index.get(day)
        return i is not None and self.nifty_average[i] is not None and self.benchmark["close"][i] > self.nifty_average[i]

    def strength(self, day) -> dict:
        """{symbol: percentile of the six-month return within the month's pool} for liquid stocks."""
        if day not in self._strength:
            returns = {}
            for symbol in self.pools.get((day.year, day.month), []):
                s = self.stocks[symbol]
                i = s.index.get(day)
                if i is None or i < 126:
                    continue
                traded = sorted(c * v for c, v in zip(s.close[i - 125:i + 1], s.volume[i - 125:i + 1]))
                if traded[len(traded) // 2] >= self.common["min_median_value_traded_rs"]:
                    returns[symbol] = s.close[i] / s.close[i - 126] - 1
            ordered = sorted(returns.values())
            self._strength[day] = {s: 100 * bisect_left(ordered, r) / max(1, len(ordered) - 1) for s, r in returns.items()}
        return self._strength[day]


def decide(name: str, market: Market, day, held: dict, rules: dict) -> list[dict]:
    """What to do at the next open, from candles up to `day`: sales first, then buys, strongest first."""
    orders = []
    for symbol in held:
        s = market.stocks.get(symbol)
        i = s.index.get(day) if s else None
        if i is not None and (why := exit_signal(name, s, i, rules)):
            orders.append({"symbol": symbol, "side": "sell", "why": why})
    if not market.open_for_buys(day):
        return orders
    setup = SETUPS[name]
    for symbol, strength in sorted(market.strength(day).items(), key=lambda kv: (-kv[1], kv[0])):
        if symbol in held:
            continue
        s = market.stocks[symbol]
        i = s.index[day]
        if found := setup(s, i, rules, strength):
            orders.append({"symbol": symbol, "side": "buy", "close": s.close[i], "score": strength, **found})
    return orders


def advance(cash: float, held: dict, orders: list[dict], day, bar, rules: dict, common: dict, config: dict):
    """One session: waiting orders at the open, then stops, targets and the time limit.

    `bar(symbol)` gives (open, high, low, close) or None. Returns (cash, fills, trades, outcomes).
    """
    slip, costs = config["backtest"]["slippage_pct"] / 100, config["costs"]
    fills, trades, outcomes = [], [], {}

    def sell(symbol, price, why):
        nonlocal cash
        p = held.pop(symbol)
        price *= 1 - slip
        fee = delivery(p["qty"] * price, "sell", costs)["total"]
        cash += p["qty"] * price - fee
        fills.append({"symbol": symbol, "date": day, "side": "sell", "qty": p["qty"], "price": price, "charges": fee})
        trades.append({"symbol": symbol, "entry_day": p["day"], "exit_day": day, "qty": p["qty"], "entry": p["entry"],
                       "exit": price, "why": why, "pnl": p["qty"] * (price - p["entry"]) - fee - p["charges"]})

    for order in orders:
        symbol, found = order["symbol"], bar(order["symbol"])
        if order["side"] == "sell":
            if symbol in held and found:
                sell(symbol, found[0], order["why"])
                outcomes[symbol] = ("filled", "sold")
            continue
        if symbol in held or len(held) >= rules["max_open_positions"]:
            outcomes[symbol] = ("cancelled", "already held or no free slot")
            continue
        if not found:
            outcomes[symbol] = ("cancelled", "no price that day")
            continue
        price, stop, target = found[0], order["stop"], order["target"]
        entry = price * (1 + slip)
        if price <= stop or price > order["close"] * (1 + common["max_chase_pct"] / 100) or (target and price >= target):
            outcomes[symbol] = ("cancelled", "opened too far from the signal")
            continue
        equity = cash + sum(p["qty"] * p["last"] for p in held.values())
        qty = min(floor(equity * common["risk_per_trade_pct"] / 100 / (entry - stop)),
                  floor(equity * common["max_position_pct"] / 100 / entry))
        fee = delivery(qty * entry, "buy", costs)["total"] if qty > 0 else 0
        if qty <= 0 or qty * entry + fee > cash:
            outcomes[symbol] = ("cancelled", "not affordable")
            continue
        cash -= qty * entry + fee
        held[symbol] = {"day": day, "qty": qty, "entry": entry, "stop": stop, "first_stop": stop,
                        "target": target or float("inf"), "atr": entry - stop, "sessions": 0, "charges": fee,
                        "last": entry, "high": entry}
        fills.append({"symbol": symbol, "date": day, "side": "buy", "qty": qty, "price": entry, "charges": fee})
        outcomes[symbol] = ("filled", f"{qty} at {entry:.2f}")
    for symbol in list(held):
        p, found = held[symbol], bar(symbol)
        if found is None:
            continue
        if done := simulate.step(p, *found, p["day"] == day, rules.get("max_sessions", 10**9), 0):
            sell(symbol, *done)
    return cash, fills, trades, outcomes


def backtest(name: str, rules: dict, market: Market, days: list, config: dict, choose=None) -> dict:
    """`choose` replaces `decide` for a study of rules that are not traded."""
    common = config["strategies"]["common"]
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    cash, held, orders, trades, curve, charges = float(start), {}, [], [], [], 0.0
    for day in days:
        def bar(symbol):
            s = market.stocks[symbol]
            i = s.index.get(day)
            return None if i is None else (s.open[i], s.high[i], s.low[i], s.close[i])

        # a holding that stopped trading long ago is written off at its last price
        for symbol in list(held):
            s = market.stocks[symbol]
            if day not in s.index and (day - s.date[bisect_left(s.date, day) - 1]).days > 30:
                p = held.pop(symbol)
                cash += p["qty"] * p["last"]
                trades.append({"symbol": symbol, "entry_day": p["day"], "exit_day": day, "qty": p["qty"], "entry": p["entry"],
                               "exit": p["last"], "why": "stopped trading", "pnl": p["qty"] * (p["last"] - p["entry"]) - p["charges"]})
        cash, fills, done, _ = advance(cash, held, orders, day, bar, rules, common, config)
        trades += done
        charges += sum(f["charges"] for f in fills)
        curve.append((day, cash + sum(p["qty"] * p["last"] for p in held.values())))
        orders = (choose or decide)(name, market, day, held, rules)
    return {"trades": trades, "curve": curve, "start": start, "charges": charges}


def pool_curve(market: Market, days: list) -> list[tuple]:
    """An equal share of each month's pool, without costs: what picking at random would have done."""
    value, out, previous = 1.0, [], None
    for day in days:
        moves = []
        if previous:
            for symbol in market.pools.get((day.year, day.month), []):
                s = market.stocks[symbol]
                i = s.index.get(day)
                if i and s.date[i - 1] == previous:
                    moves.append(s.close[i] / s.close[i - 1] - 1)
        value *= 1 + (sum(moves) / len(moves) if moves else 0)
        out.append((day, value))
        previous = day
    return out


def yearly(curve: list[tuple]) -> float:
    years = max((curve[-1][0] - curve[0][0]).days / 365.25, 1 / 365.25)
    return 100 * ((curve[-1][1] / curve[0][1]) ** (1 / years) - 1)


def monthly(curve: list[tuple]) -> dict:
    last = {}
    for day, value in curve:
        last[(day.year, day.month)] = value
    months = sorted(last)
    return {m: last[m] / last[p] - 1 for p, m in zip(months, months[1:])}


def luck(leads: list[float], block: int, resamples: int, seed: int = 1) -> float:
    """Share of block-resampled histories in which the average monthly lead is not above zero."""
    if len(leads) < block * 2:
        return 1.0
    rng, n, worse = random.Random(seed), len(leads), 0
    for _ in range(resamples):
        total, taken = 0.0, 0
        while taken < n:
            at = rng.randrange(n)
            for k in range(min(block, n - taken)):
                total += leads[(at + k) % n]
                taken += 1
        worse += total <= 0
    return worse / resamples


def judge(result: dict, pool: list[tuple], benchmark: dict, config: dict) -> dict:
    """The pass mark written in docs/STRATEGIES.md."""
    test = config["strategies"]["test"]
    curve = result["curve"]
    halves = []
    for first, last in test["halves"]:
        inside = lambda rows: [(d, v) for d, v in rows if date.fromisoformat(first) <= d <= date.fromisoformat(last)]
        mine, pooled = inside(curve), inside(pool)
        if len(mine) < 250:
            continue
        nifty = report.benchmark_figures(benchmark, [d for d, _ in mine])["per_year_pct"]
        halves.append({"from": mine[0][0].year, "to": mine[-1][0].year, "per_year": yearly(mine), "nifty": nifty,
                       "pool": yearly(pooled)})
    peak, fall = result["start"], 0.0
    for _, value in curve:
        peak = max(peak, value)
        fall = max(fall, 100 * (1 - value / peak))
    mine, pooled = monthly(curve), monthly(pool)
    chance = luck([mine[m] - pooled[m] for m in sorted(mine) if m in pooled], test["block_months"], test["resamples"])
    trades = result["trades"]
    failed = []
    if len(halves) < len(test["halves"]) or any(h["per_year"] <= max(h["nifty"], h["pool"]) or h["per_year"] <= 0 for h in halves):
        failed.append("did not beat both Nifty and the pool in both periods")
    if fall > test["worst_fall_pct_at_most"]:
        failed.append(f"fell {fall:.0f}% from a peak")
    if len(trades) < test["min_trades"]:
        failed.append("too few trades")
    if chance >= test["significance"]:
        failed.append("its lead over the pool could easily be luck")
    return {"passes": not failed, "failed": failed, "halves": halves, "worst_fall": fall, "trades": len(trades),
            "win_pct": 100 * sum(t["pnl"] > 0 for t in trades) / len(trades) if trades else 0,
            "per_year": yearly(curve), "luck": chance, "charges": result["charges"]}


def test(store: Store, config: dict, now: datetime, say=print) -> dict:
    say("Loading prices")
    data, benchmark, _, _ = report.load(store, config, now)
    data = unbroken(data, config["data"]["broken_series_rise_pct"])
    first = date.fromisoformat(config["strategies"]["test"]["halves"][0][0])
    days = [d for d in benchmark["date"] if d >= first]
    if len(days) < 500:
        raise ValueError("not enough history; run: tr fetch allstocks")
    say(f"Preparing {len(data)} stocks")
    market = Market(data, benchmark, config, days)
    pool = pool_curve(market, days)
    out = {}
    for name, rules in config["strategies"]["daily"].items():
        say(f"Testing {rules['name']}")
        out[name] = judge(backtest(name, rules, market, days, config), pool, benchmark, config)
        say("  " + describe(out[name]))
    return out


def describe(r: dict) -> str:
    halves = "; ".join(f"{h['from']}-{h['to']} {h['per_year']:+.1f}% a year (Nifty {h['nifty']:+.1f}%, pool {h['pool']:+.1f}%)"
                       for h in r["halves"])
    return (f"{'PASSES' if r['passes'] else 'does not pass'}. {halves}. Worst fall {r['worst_fall']:.0f}%, "
            f"{r['trades']} trades, {r['win_pct']:.0f}% won, luck {r['luck']:.3f}."
            + ("" if r["passes"] else " Why not: " + "; ".join(r["failed"]) + "."))


# ---- forward, with fake money ----

def recent(store: Store, config: dict, now: datetime) -> tuple[dict, dict]:
    """About four years of candles known now: enough for the weekly patterns and for the 200-day EMAs to settle."""
    since = now.date() - timedelta(days=1500)
    data = {}
    for symbol, *values in store.query(f"select symbol, {', '.join(report.FIELDS)} from candles_day where date >= ? "
                                       "and published_at <= ? order by symbol, date", since, utc(now)):
        series = data.setdefault(symbol, {f: [] for f in report.FIELDS})
        for f, value in zip(report.FIELDS, values):
            series[f].append(value)
    name, vix = [s.split(":", 1)[1] for s in config["universe"]["indices"]]
    data.pop(vix, None)
    benchmark = data.pop(name, {f: [] for f in report.FIELDS})
    return unbroken(data, config["data"]["broken_series_rise_pct"]), benchmark


def run(store: Store, config: dict, now: datetime, say=print) -> None:
    """Fill what was waiting, apply exits, then write orders for the next open."""
    data, benchmark = recent(store, config, now)
    days = benchmark["date"]
    if len(days) < 260:
        say("  strategies: not enough price history yet")
        return
    latest, cutoff, common = days[-1], utc(now), config["strategies"]["common"]
    opens = time.fromisoformat(config["paper"]["market_opens_at"])
    market = Market(data, benchmark, config, days[-30:])
    fresh = latest >= broker.previous_session(now.astimezone(IST).date(), set(config["data"]["holidays"]))
    for name, rules in config["strategies"]["daily"].items():
        state, held = broker.account(store, name, config), broker.positions(store, name)
        for symbol, p in held.items():
            broker.adjust_for_splits(store, symbol, p)
            if symbol not in market.stocks and symbol in data:
                market.stocks[symbol] = Stock(data[symbol])
        for day in [d for d in days if state["last_day"] and d > state["last_day"]]:
            start = utc(datetime.combine(day, opens, IST))
            rows = store.query("select symbol, signal_day, created_at, side, close, stop, target, note from strategy_orders "
                               "where desk = ? and status = 'waiting' and signal_day < ? order by side desc, score desc, symbol",
                               name, day)
            orders, bad, news = [], flags.flagged(store, config, start), impact.Reader(store, start)
            for symbol, signal_day, created, side, close, stop, target, why in rows:
                if side == "buy" and symbol in bad:
                    finish(store, name, symbol, signal_day, "cancelled", f"red flag: {bad[symbol]}")
                    continue
                if side == "buy" and (against := news.blocks(symbol)):
                    finish(store, name, symbol, signal_day, "cancelled", against)
                    continue
                if created >= start:
                    finish(store, name, symbol, signal_day, "cancelled", "written after that day's open")
                    continue
                orders.append({"symbol": symbol, "side": side, "close": close, "stop": stop, "target": target,
                               "why": why, "signal_day": signal_day})
            orders = news.sales(held, orders) + orders
            state["cash"], fills, trades, outcomes = advance(state["cash"], held, orders, day,
                                                             lambda s: broker.bar(store, s, day, cutoff), rules, common, config)
            for order in orders:
                finish(store, name, order["symbol"], order["signal_day"], *outcomes.get(order["symbol"], ("cancelled", "not held")))
            # a new holding remembers the candle it was sized on, to follow splits
            for symbol, p in held.items():
                if "ref_day" not in p:
                    p["ref_day"], p["ref_close"] = day, broker.bar(store, symbol, day, cutoff)[3]
            store.put("paper_fills", [{"desk": name} | f for f in fills])
            store.put("paper_trades", [{"desk": name} | t for t in trades])
            for f in fills:
                say(f"  {name}: fake {f['side']} {f['qty']} {f['symbol']} at {f['price']:,.2f}")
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
        known = {r[0] for r in store.query("select symbol from strategy_orders where desk = ? and signal_day = ?", name, latest)}
        orders = [o for o in decide(name, market, latest, held, rules)
                  if o["symbol"] not in known and not (o["side"] == "buy" and (control.paused() or o["symbol"] in flags.flagged(store, config, cutoff) or impact.Reader(store, cutoff).blocks(o["symbol"])))]
        store.put("strategy_orders", [{"desk": name, "symbol": o["symbol"], "signal_day": latest, "created_at": cutoff,
                                       "side": o["side"], "close": o.get("close"), "stop": o.get("stop"),
                                       "target": o.get("target"), "score": o.get("score"), "status": "waiting",
                                       "note": o.get("why", "")} for o in orders])
        if orders:
            say(f"  {name}: {len(orders)} order(s) written from {latest}")

    curve.run(store, config, now, market, data, days, fresh, say=say)
    momentum.run(store, config, now, market, days, fresh, say=say)


def desks(config: dict) -> dict:
    """Every strategy account that keeps its own orders, with its settings."""
    return config["strategies"]["daily"] | config["strategies"]["monthly"] | config["strategies"]["curve"]


def finish(store: Store, desk: str, symbol: str, signal_day, status: str, note: str) -> None:
    store.query("update strategy_orders set status = ?, note = ? where desk = ? and symbol = ? and signal_day = ?",
                status, note, desk, symbol, signal_day)


def save_test(results: dict, data_dir: Path, now: datetime) -> None:
    data_dir.mkdir(exist_ok=True)
    (data_dir / "strategy_test.json").write_text(json.dumps({"made": str(now.date()), "results": results}), encoding="utf-8")
