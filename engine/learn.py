"""The trade log, and what can be learned from it.

Every fake buy of every account is logged with what the charts showed before that day's open, and
what happened after. Buys that were not taken are logged too, with what the stock did anyway.
Nothing here changes a trading rule: ideas are listed and tested, and you decide.
"""

import json
from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from pathlib import Path

from engine.backtest import report, signals, simulate
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import flags
from engine.strategies import board, candles, daily, levels, lines, shapes, verdict

FOLLOW = 20      # sessions a skipped buy is followed for
TAGS = {  # start of the reason in engine/strategies/verdict.py: (tag, words)
    "Uptrend": ("uptrend", "in an uptrend"), "Downtrend": ("downtrend", "in a downtrend"),
    "Daily pattern pointing up": ("daily_up", "a daily pattern pointing up"),
    "Daily pattern pointing down": ("daily_down", "a daily pattern pointing down"),
    "Weekly pattern pointing up": ("weekly_up", "a weekly pattern pointing up"),
    "Weekly pattern pointing down": ("weekly_down", "a weekly pattern pointing down"),
    "Recent candles lean up": ("candles_up", "candle signals leaning up"),
    "Recent candles lean down": ("candles_down", "candle signals leaning down"),
    "Stronger": ("stronger", "stronger than the Nifty"), "Weaker": ("weaker", "weaker than the Nifty"),
    "The Nifty is below": ("market_down", "the Nifty below its average"),
    "Above the top envelope line": ("above_envelope", "the price above the top envelope line"),
    "Above the top Bollinger band": ("above_bollinger", "the price above the top Bollinger band"),
    "Below the bottom band": ("below_bands", "the price below a bottom band"),
}
WORDS = {tag: words for tag, words in TAGS.values()}


def tags(points: list) -> list[str]:
    return [tag for _, text in points for start, (tag, _) in TAGS.items() if text.startswith(start)]


def history(store: Store, symbol: str, before: date, count: int = 650) -> list:
    return [list(r) for r in store.query("select date, open, high, low, close, volume from candles_day "
                                         "where symbol = ? and date < ? order by date desc limit ?", symbol, before, count)][::-1]


def seen(store: Store, config: dict, symbol: str, day: date) -> dict:
    """What could be known before that day's open: patterns, signals, values and context."""
    rows = history(store, symbol, day)
    if len(rows) < 30:
        return {"tags": [], "note": "too little price history"}
    c = config["strategies"]["levels"]
    days, opens, high, low, close = ([r[k] for r in rows] for k in (0, 1, 2, 3, 4))
    index = config["universe"]["indices"][0].split(":", 1)[1]
    nifty = [r[4] for r in history(store, index, day, 300)]
    points = verdict.read(rows, rows[-1][0], nifty, config)
    recent = rows[-c["shapes"]["lookback_candles"]:]
    atr = ind.atr_all([r[2] for r in recent], [r[3] for r in recent], [r[4] for r in recent])[-1]
    names = lambda found: [f"{f['name']} ({f.get('status', f.get('side'))})" for f in found]
    weeks = shapes.weeks(rows, day)
    weekly = (shapes.read([str(r[0]) for r in weeks], [r[2] for r in weeks], [r[3] for r in weeks], [r[4] for r in weeks],
                          ind.atr_all([r[2] for r in weeks], [r[3] for r in weeks], [r[4] for r in weeks])[-1],
                          c["shapes"]["weekly_pivot"], c["shapes"]) if len(weeks) > 15 else [])
    sector = store.query("select arg_max(sector, published_at) from sectors where symbol = ?", symbol)[0][0]
    mean = lambda n: round(sum(close[-n:]) / n, 2) if len(close) >= n else None
    volume = [r[5] for r in rows[-21:]]
    opening = utc(datetime.combine(day, time.fromisoformat(config["paper"]["market_opens_at"]), IST))
    found = lines.band_signals(close, config)
    bands = [s["name"] for s in found["signals"]] if found else []
    below = ["below_bands"] if any(n.startswith("below") for n in bands) else []     # logged, but no points
    return {"tags": tags(points) + below, "score": sum(p for p, _ in points), "reasons": [t for _, t in points],
            "band_signals": bands,
            "daily_patterns": names(shapes.read([str(d) for d in days[-len(recent):]], high[-len(recent):],
                                                low[-len(recent):], close[-len(recent):], atr, c["pivot"], c["shapes"]) if atr else []),
            "weekly_patterns": names(weekly),
            "candle_signals": names(candles.read([str(d) for d in days], opens, high, low, close, shapes.usual_range(high, low))),
            "values": {"close": close[-1], "average_50": mean(50), "average_200": mean(200),
                       "below_year_high_pct": round(100 * (1 - close[-1] / max(high[-252:])), 1),
                       "three_month_pct": round(100 * (close[-1] / close[-64] - 1), 1) if len(close) > 63 else None,
                       "volume_against_20_days": round(volume[-1] / (sum(volume[:-1]) / len(volume[:-1])), 2)
                       if len(volume) > 1 and sum(volume[:-1]) else None,
                       "usual_range_pct": round(100 * atr / close[-1], 1) if atr else None},
            "sector": sector, "red_flag": flags.flagged(store, config, opening).get(symbol)}


def rule(store: Store, config: dict, desk: str, symbol: str, day: date) -> dict:
    """Who bought, under which rule, and the numbers of the order."""
    if desk == config["paper"]["my_desk"]:
        found = store.query("select stop, target, qty from paper_requests where symbol = ? and side = 'buy' "
                            "and status = 'filled' and created_at < ? order by created_at desc limit 1",
                            symbol, datetime.combine(day + timedelta(days=1), time.min))
        stop, target = found[0][:2] if found else (None, None)
        return {"who": "you", "stop": stop, "target": target}
    out = {"who": desk, "rule": board.RULES.get(desk)}
    for table, fields in (("strategy_orders", "signal_day, close, stop, target, score"),
                          ("paper_orders", "signal_day, close, null, null, score")):
        side = "and side = 'buy'" if table == "strategy_orders" else ""
        found = store.query(f"select {fields} from {table} where desk = ? and symbol = ? and signal_day < ? {side} "
                            "order by signal_day desc limit 1", desk, symbol, day)
        if found:
            signal_day, close, stop, target, score = found[0]
            out |= {"signal_day": str(signal_day), "close_then": close, "stop": stop, "target": target, "score": score}
            chart = store.query("select entry, stop, target from paper_levels where desk = ? and symbol = ? and signal_day = ?",
                                desk, symbol, signal_day)
            if chart:
                out |= dict(zip(("entry", "stop", "target"), chart[0]))
            detail = store.query("select detail from scan_results where desk = 'swing' and symbol = ? and date = ?",
                                 symbol, signal_day)
            if detail and desk != "momentum":
                out["screen"] = detail[0][0]
            break
    return out


def put(store: Store, desk: str, symbol: str, day: date, kind: str, data: dict, closed: bool) -> None:
    store.put("trade_log", [{"desk": desk, "symbol": symbol, "day": day, "kind": kind,
                             "data": json.dumps(data, default=str), "closed": closed}])


def update(store: Store, config: dict, now: datetime, say=print) -> int:
    """Log what is new. Safe to run any number of times."""
    rows = {(d, s, day, k): (json.loads(data), closed)
            for d, s, day, k, data, closed in store.query("select desk, symbol, day, kind, data, closed from trade_log")}
    today, added = now.astimezone(IST).date(), 0

    for desk, symbol, day, qty, price in store.query("select desk, symbol, date, qty, price from paper_fills where side = 'buy'"):
        if (desk, symbol, day, "trade") not in rows:
            data = {"qty": qty, "price": price} | rule(store, config, desk, symbol, day) | {"at_buy": seen(store, config, symbol, day)}
            put(store, desk, symbol, day, "trade", data, False)
            rows[desk, symbol, day, "trade"] = (data, False)
            added += 1

    for desk, symbol, first, last, qty, price, why, pnl in store.query(
            "select desk, symbol, entry_day, exit_day, qty, exit, why, pnl from paper_trades"):
        data, closed = rows.get((desk, symbol, first, "trade"), (None, True))
        if closed:
            continue
        held = store.query("select date, high, low from candles_day where symbol = ? and date between ? and ?", symbol, first, last)
        if last >= today or not held or max(r[0] for r in held) < last:
            continue              # the last day's candle is not stored yet
        charges = store.query("select coalesce(sum(charges), 0) from paper_fills where desk = ? and symbol = ? "
                              "and (date = ? and side = 'buy' or date = ? and side = 'sell')", desk, symbol, first, last)[0][0]
        entry = data["price"]
        data["after"] = {"day": str(last), "price": price, "why": why, "sessions": len(held), "charges": charges,
                         "pnl": pnl, "pct": 100 * pnl / (entry * qty),
                         "best_pct": round(100 * (max(r[1] for r in held) / entry - 1), 2),
                         "worst_pct": round(100 * (min(r[2] for r in held) / entry - 1), 2),
                         "at_sell": seen(store, config, symbol, last)}
        put(store, desk, symbol, first, "trade", data, True)
        added += 1

    for table, name in (("intraday_trades", "'intraday'"), ("intraday_strategy_trades", "strategy")):
        for desk, day, symbol, qty, entry_at, entry, exit_at, price, why, charges, pnl in store.query(
                f"select {name}, day, symbol, qty, entry_at, entry, exit_at, exit, why, charges, pnl from {table} where day < ?", today):
            kind = f"trade {entry_at:%H:%M}" if entry_at else "trade"
            if (desk, symbol, day, kind) in rows:
                continue
            high, low = store.query("select max(high), min(low) from candles_minute where symbol = ? and ts between ? and ?",
                                    symbol, entry_at, exit_at)[0]
            put(store, desk, symbol, day, kind, {
                "who": desk, "rule": board.RULES.get(desk) or board.RULES.get("orb"), "qty": qty, "price": entry,
                "entry_at": entry_at, "at_buy": seen(store, config, symbol, day),
                "after": {"day": str(day), "price": price, "why": why, "sessions": 1, "charges": charges, "pnl": pnl,
                          "pct": 100 * pnl / (entry * qty), "best_pct": high and round(100 * (high / entry - 1), 2),
                          "worst_pct": low and round(100 * (low / entry - 1), 2)}}, True)
            added += 1

    # buys that were not taken, and what the stock did in the sessions after
    skipped = store.query("select desk, symbol, signal_day, note, stop, target from strategy_orders "
                          "where status = 'cancelled' and side = 'buy'")
    skipped += store.query("select desk, symbol, signal_day, note, null, null from paper_orders where status = 'cancelled'")
    skipped += [(config["paper"]["my_desk"], s, d, n, a, b) for s, d, n, a, b in store.query(
        "select symbol, cast(created_at as date), note, stop, target from paper_requests "
        "where status = 'cancelled' and side = 'buy'")]
    for desk, symbol, day, why, stop, target in skipped:
        data, closed = rows.get((desk, symbol, day, "skipped"), (None, False))
        if closed:
            continue
        data = data or {"who": desk, "why_not": why, "stop": stop, "target": target,
                        "at_buy": seen(store, config, symbol, day + timedelta(days=1))}
        later = store.query("select open, high, low, close from candles_day where symbol = ? and date > ? "
                            "order by date limit ?", symbol, day, FOLLOW)
        done = len(later) == FOLLOW
        if done:
            start = later[0][0]
            first = next(("stop" if stop and low <= stop else "target" for _, high, low, _ in later
                          if stop and low <= stop or target and high >= target), None)
            data["after"] = {"sessions": FOLLOW, "pct": round(100 * (later[-1][3] / start - 1), 2), "reached": first}
        if done or (desk, symbol, day, "skipped") not in rows:
            put(store, desk, symbol, day, "skipped", data, done)
            rows[desk, symbol, day, "skipped"] = (data, done)
            added += 1
    if added:
        say(f"  trade log: {added} entries added or finished")
    return added


# ---- what the log says ----

def entries(store: Store) -> list[dict]:
    return [{"desk": d, "kind": k.split()[0]} | json.loads(data)
            for d, k, data in store.query("select desk, kind, data from trade_log order by day, desk, symbol")]


def figures(trades: list) -> dict:
    n = len(trades)
    mean = lambda key: sum(t["after"][key] or 0 for t in trades) / n if n else None
    return {"closed": n, "won_pct": 100 * sum(t["after"]["pnl"] > 0 for t in trades) / n if n else None,
            "avg_pct": mean("pct"), "total": sum(t["after"]["pnl"] for t in trades),
            "best_pct": mean("best_pct"), "worst_pct": mean("worst_pct")}


def scorecard(store: Store, config: dict, data_dir: Path | None = None) -> dict:
    need = config["strategies"]["learning"]["closed_trades_needed"]
    rows = entries(store)
    trades = [r for r in rows if r["kind"] == "trade" and "after" in r]
    known = config["strategies"]["daily"] | config["strategies"]["monthly"] | config["strategies"]["curve"] | config["strategies"].get("intraday", {})
    names = {config["paper"]["my_desk"]: "You", "intraday": "Intraday desk"} | {k: v["name"] for k, v in known.items()}
    desks = [{"desk": d, "name": names.get(d, d), "open": sum(r["desk"] == d and r["kind"] == "trade" and "after" not in r for r in rows)}
             | figures([t for t in trades if t["desk"] == d])
             for d in sorted({r["desk"] for r in rows if r["kind"] == "trade"})]
    groups = []
    for tag, words in WORDS.items():
        inside = [t for t in trades if tag in t["at_buy"]["tags"]]
        outside = [t for t in trades if tag not in t["at_buy"]["tags"]]
        if inside:
            groups.append({"tag": tag, "words": words, "with": figures(inside), "without": figures(outside),
                           "enough": len(inside) >= need and len(outside) >= need})
    later = [r for r in rows if r["kind"] == "skipped" and "after" in r]
    tested = {}
    if data_dir and (data_dir / "learning_ideas.json").is_file():
        tested = json.loads((data_dir / "learning_ideas.json").read_text(encoding="utf-8"))
    return {"need": need, "closed": len(trades), "enough": len(trades) >= need, "desks": desks, "groups": groups,
            "skipped": {"followed": len(later), "waiting": sum(r["kind"] == "skipped" and "after" not in r for r in rows),
                        "avg_pct": sum(r["after"]["pct"] for r in later) / len(later) if later else None},
            "ideas": [{"tag": g["tag"], "text": f"Skip buys made with {g['words']}",
                       "log": f"{g['with']['closed']} such trades averaged {g['with']['avg_pct']:+.1f}%, the rest {g['without']['avg_pct']:+.1f}%",
                       "past": tested.get(g["tag"])} for g in weak(groups, config)]}


def weak(groups: list, config: dict) -> list:
    gap = config["strategies"]["learning"]["worse_by_pct"]
    return [g for g in groups if g["enough"] and g["with"]["avg_pct"] <= g["without"]["avg_pct"] - gap]


def test_ideas(store: Store, config: dict, now: datetime, data_dir: Path, say=print) -> None:
    """Try each idea from the log on past swing signals. Run weekly; slow only when there is an idea."""
    wanted = [i["tag"] for i in scorecard(store, config)["ideas"]]
    if not wanted:
        say("  learning: no idea to test yet")
        return
    data, benchmark, vix, world = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    picks, moods, _ = signals.candidates(data, benchmark, vix, world, config, date.fromisoformat(config["backtest"]["start"]))
    least = config["rules"]["signals"]["min_total_score"]
    found = {}
    for day, chosen in picks.items():
        for p in chosen:
            if (p["score"] or 0) >= least and p["symbol"] in data:
                b = data[p["symbol"]]
                i = bisect_right(b["date"], day)
                rows = [list(r) for r in zip(*(b[k][max(0, i - 650):i] for k in ("date", "open", "high", "low", "close", "volume")))]
                found[p["symbol"], day] = tags(verdict.read(rows, day, benchmark["close"][:bisect_right(benchmark["date"], day)], config))
    spans = [[d for d in benchmark["date"] if date.fromisoformat(a) <= d <= date.fromisoformat(b)]
             for a, b in config["strategies"]["test"]["halves"]]
    run = lambda chosen: [simulate.measure(levels.backtest(data, s, chosen, moods, config)) for s in spans]
    base = run(picks)
    out = {}
    for tag in wanted:
        with_rule = run({d: [p for p in c if tag not in found.get((p["symbol"], d), [])] for d, c in picks.items()})
        better = all(a["per_year_pct"] > b["per_year_pct"] and a["max_drawdown_pct"] <= b["max_drawdown_pct"]
                     for a, b in zip(with_rule, base))
        out[tag] = {"better": better, "text": "; ".join(
            f"{s[0].year}-{s[-1].year}: {a['per_year_pct']:+.1f}% a year against {b['per_year_pct']:+.1f}% now"
            for s, a, b in zip(spans, with_rule, base))}
        say(f"  learning idea {tag}: {'better' if better else 'not better'} on past prices")
    data_dir.mkdir(exist_ok=True)
    (data_dir / "learning_ideas.json").write_text(json.dumps(out), encoding="utf-8")
