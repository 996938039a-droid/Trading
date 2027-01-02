"""Builds what each screen shows, from the local database. Fake money only."""

import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import pandas as pd

from engine import control

from engine.strategies import board, candles, levels, lines, shapes, verdict
from engine.strategies import daily as strategies_daily
from engine.screeners.screen import vetoes
from engine.alerts import push
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.features import indicators as ind
from engine.news import flags, watch
from engine import learn
from engine.features import pairs
from engine.news import reading, reports
from engine.paper import broker, manual, snapshots
from engine.screeners import screen
from engine.simulate import engine as simulator, paths

BARS_SHOWN = 130
PATHS_SHOWN = 300
DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def clean(value):
    """Make a value safe for JSON."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (np.floating, float)):
        return None if math.isnan(value) or math.isinf(value) else round(float(value), 4)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def records(store: Store, sql: str, names: str, *values) -> list[dict]:
    return [dict(zip(names.split(), row)) for row in store.query(sql, *values)]


def bars(store: Store, symbol: str, cutoff, count: int = BARS_SHOWN) -> list[list]:
    rows = store.query("select date, open, high, low, close, volume from candles_day where symbol = ? and published_at <= ? "
                       "order by date desc limit ?", symbol, cutoff, count)
    return [list(r) for r in rows[::-1]]


def change(rows: list, sessions: int) -> float | None:
    return 100 * (rows[-1][1] / rows[-1 - sessions][1] - 1) if len(rows) > sessions and rows[-1 - sessions][1] else None


def world(store: Store, cutoff) -> list[dict]:
    out = {}
    for series, day, value in store.query("select series, date, value from global_series where published_at <= ? "
                                          "order by series, date", cutoff):
        out.setdefault(series, []).append((day, value))
    return [{"name": name, "value": rows[-1][1], "date": rows[-1][0], "change_5d": change(rows, 5),
             "change_20d": change(rows, 20), "trend": [v for _, v in rows[-60:]]} for name, rows in out.items()]


def sector_quadrant(market) -> list[dict]:
    """Each sector's median 3-month return (strength) and how it changed in the last month."""
    sector_of, found = market.shared()["sector_of"], {}
    for symbol in market.pool:
        b = market.bars.get(symbol)
        if symbol in sector_of and b and len(b["close"]) > 84:
            c = b["close"]
            found.setdefault(sector_of[symbol], []).append((c[-1] / c[-64] - 1, c[-22] / c[-85] - 1))
    return [{"name": name, "stocks": len(v), "strength": 100 * float(np.median([a for a, _ in v])),
             "momentum": 100 * float(np.median([a - b for a, b in v]))}
            for name, v in sorted(found.items()) if len(v) >= 3]


def sample_paths(sim, symbol: str, mood: str, close: float, atr: float, config: dict) -> list:
    """A few hundred possible paths as price ratios to the signal close, for what-if sliders."""
    rules = simulator.exits(config)
    history, _ = sim.history(symbol, mood)
    block = config["simulator"]["block_days"]
    if len(history) < block:
        return []
    rng = np.random.default_rng(config["simulator"]["seed"])
    drawn = paths.draw(history, PATHS_SHOWN, rules["max_sessions"], block, rng)
    return np.round(paths.prices(drawn, close) / close, 4).tolist()


def stock_list(store: Store, cutoff) -> list[list]:
    """[symbol, name, last close] for every stock that traded in the last ten days."""
    names = dict(store.query("select symbol, name from companies"))
    rows = store.query("select symbol, arg_max(close, date), max(date) from candles_day where published_at <= ? "
                       "group by symbol having max(date) >= ? order by symbol", cutoff, cutoff.date() - timedelta(days=10))
    return [[s, names.get(s, ""), close] for s, close, _ in rows if not s.startswith(("NIFTY", "INDIA VIX"))]


def technicals(rows: list) -> dict:
    """The usual indicators on daily candles [date, open, high, low, close, volume]. None where history is short."""
    high, low, close, volume = ([r[k] for r in rows] for k in (2, 3, 4, 5))
    swing, atr, trend, momentum = ind.rsi(close), ind.atr(high, low, close), ind.adx(high, low, close), ind.macd(close)
    average = lambda n: sum(close[-n:]) / n if len(close) >= n else None
    return {"day": str(rows[-1][0]), "rsi": swing, "atr": atr, "atr_pct": 100 * atr / close[-1] if atr else None,
            "adx": trend["adx"] if trend else None, "macd": momentum["histogram"] if momentum else None,
            "sma50": average(50), "sma200": average(200),
            "volume_times": ind.relative_volume([v or 0 for v in volume])}


def industry_list(store: Store, cutoff, ideas: dict) -> dict:
    """Every stock with a known sector: its industry and the figures to compare it with its neighbours."""
    groups = {}
    for table, column in (("sectors", "sector"), ("industries", "industry")):
        for symbol, value in store.query(f"select symbol, arg_max({column}, published_at) from {table} "
                                         "where published_at <= ? group by symbol", cutoff):
            groups.setdefault(symbol, {})[column] = value
    names = dict(store.query("select symbol, name from companies"))
    out = {}
    for symbol, found in groups.items():
        rows = bars(store, symbol, cutoff, 252)
        if len(rows) < 2 or rows[-1][0] < cutoff.date() - timedelta(days=10):
            continue
        close = [r[4] for r in rows]
        change = lambda n: 100 * (close[-1] / close[-n - 1] - 1) if len(close) > n else None
        traded = sorted(r[4] * r[5] for r in rows[-20:])
        out[symbol] = {"sector": found.get("sector"), "industry": found.get("industry"), "name": names.get(symbol, ""),
                       "close": close[-1], "d1": change(1), "m1": change(21), "m3": change(63), "y1": change(251),
                       "off_high": 100 * (close[-1] / max(r[2] for r in rows) - 1),
                       "traded_cr": traded[len(traded) // 2] / 1e7, "score": ideas.get(symbol), "tech": technicals(rows)}
    return out


def year_range(store: Store, symbol: str, cutoff) -> dict | None:
    """Highest and lowest price of the last 252 sessions."""
    rows = bars(store, symbol, cutoff, 252)
    return {"high": max(r[2] for r in rows), "low": min(r[3] for r in rows), "sessions": len(rows)} if rows else None


def chart_shapes(store: Store, config: dict, symbol: str, cutoff) -> list[dict]:
    rows = bars(store, symbol, cutoff, config["strategies"]["levels"]["shapes"]["lookback_candles"])
    if not rows:
        return []
    days, high, low, close = ([r[k] for r in rows] for k in (0, 2, 3, 4))
    return shapes.read([str(d) for d in days], high, low, close, levels.ind.atr_all(high, low, close)[-1],
                       config["strategies"]["levels"]["pivot"], config["strategies"]["levels"]["shapes"])


def chart_candles(store: Store, config: dict, symbol: str, cutoff) -> list[dict]:
    rows = bars(store, symbol, cutoff, 30)
    if not rows:
        return []
    days, opens, high, low, close = ([r[k] for r in rows] for k in (0, 1, 2, 3, 4))
    return candles.read([str(d) for d in days], opens, high, low, close, shapes.usual_range(high, low))


def chart_levels(store: Store, config: dict, symbol: str, cutoff) -> dict | None:
    rows = bars(store, symbol, cutoff, 260)
    if len(rows) < 2:
        return None
    high, low, close = ([r[k] for r in rows] for k in (2, 3, 4))
    atr = levels.ind.atr_all(high, low, close)[-1]
    return levels.levels(high, low, close, len(rows) - 1, atr, config["strategies"]["levels"])


def weekly_view(store: Store, config: dict, symbol: str, cutoff) -> dict:
    c = config["strategies"]["levels"]["shapes"]
    rows = shapes.weeks(bars(store, symbol, cutoff, 650), cutoff.replace(tzinfo=timezone.utc).astimezone(IST).date())
    found = []
    if len(rows) > 1:
        days, high, low, close = ([r[k] for r in rows] for k in (0, 2, 3, 4))
        found = shapes.read([str(d) for d in days], high, low, close, levels.ind.atr_all(high, low, close)[-1],
                            c["weekly_pivot"], c)
    return {"bars": [[str(r[0]), *r[1:]] for r in rows[-c["lookback_candles"]:]], "shapes": found}


def combined(store: Store, config: dict, market, result, cutoff) -> dict | None:
    """One signal for the stock page, as of the last finished session. It changes no trade."""
    rows = bars(store, result.symbol, cutoff, 650)
    if len(rows) < 60:
        return None
    index = config["universe"]["indices"][0].split(":", 1)[1]
    nifty = [r[4] for r in bars(store, index, cutoff, 300)]
    today = cutoff.replace(tzinfo=timezone.utc).astimezone(IST).date()
    points = verdict.read(rows, today, nifty, config)
    news = market.news()
    weight = config["strategies"]["verdict"]["points"]["news"]
    points += [(weight * value, why) for value, why in news.stock(result.symbol)["reasons"]]
    veto, unchecked = vetoes(market, result.symbol, "swing")
    out = verdict.call(points, veto, config)
    if out["new"] == "buy" and news.blocks(result.symbol):
        out["new"] = "wait"
    if news.sell(result.symbol):
        out["held"] = "exit"
    return out | {"as_of_day": str(rows[-1][0]), "unchecked": unchecked}


def stall_study(data_dir: Path) -> dict:
    try:
        return json.loads((data_dir / "stall_study.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stall_view(store: Store, config: dict, symbol: str, cutoff, study: dict) -> dict | None:
    """Levels over the last close, and how often each kind turned a rising stock back."""
    rows = bars(store, symbol, cutoff, 300)
    if len(rows) < 60:
        return None
    high, low, close = ([r[k] for r in rows] for k in (2, 3, 4))
    i, atr = len(rows) - 1, levels.ind.atr_all(high, low, close)[-1]
    if not atr:
        return None
    rules = config["strategies"]["stall"]
    return {"as_of_day": str(rows[-1][0]), "close": close[-1], "on_run": lines.run_size(high, low, close, i, atr, rules) is not None,
            "tested_on": study.get("ran"),
            "levels": [{"kind": kind, "price": price, "away_pct": 100 * (price / close[-1] - 1),
                        "past": study.get("kinds", {}).get(kind)}
                       for kind, price in lines.above(high, low, close, i, atr, config)]}


def stock(store: Store, config: dict, market, sim, result, cutoff) -> dict:
    """Everything about one stock: chart, plan, reasons, layers, simulation and news."""
    mood = market.shared()["regime"]
    out = {"symbol": result.symbol, "status": result.status, "score": result.total, "missing": result.missing_weight,
           "for": result.passed, "against": result.reasons, "unchecked": result.unchecked, "plan": result.plan,
           "facts": result.facts, "bars": bars(store, result.symbol, cutoff), "year": year_range(store, result.symbol, cutoff),
           "layers": [{"name": name, "score": layer.get("score"), "weight": layer.get("weight"),
                       "note": layer.get("reason") or ""} for name, layer in result.layers.items()],
           "news": records(store, "select published_at, title, url, tone, importance from news_items where symbol = ? "
                           "and published_at <= ? order by published_at desc limit 10",
                           "date title url tone importance", result.symbol, cutoff)}
    out["chart_levels"] = chart_levels(store, config, result.symbol, cutoff)
    out["shapes"] = chart_shapes(store, config, result.symbol, cutoff)
    out["candles"] = chart_candles(store, config, result.symbol, cutoff)
    out["weekly"] = weekly_view(store, config, result.symbol, cutoff)
    out["verdict"] = combined(store, config, market, result, cutoff)
    out["band_signals"] = lines.band_signals([r[4] for r in bars(store, result.symbol, cutoff, 300)], config)
    out["stall"] = stall_view(store, config, result.symbol, cutoff, stall_study(DATA_DIR))
    name = store.query("select name from companies where symbol = ?", result.symbol)
    out["name"] = name[0][0] if name else result.symbol
    if result.plan and mood and result.facts.get("atr"):
        close, atr = result.facts["close"], result.facts["atr"]
        qty = simulator.quantity(config, close, atr, mood)
        found = sim.run(result.symbol, mood, close, atr, qty)
        out |= {"qty": qty, "risk_rs": qty * (close - result.plan["stop"]), "sim": found,
                "paths": sample_paths(sim, result.symbol, mood, close, atr, config),
                "max_sessions": simulator.exits(config)["max_sessions"],
                "trail_atr": simulator.exits(config)["trail_atr"]}
        out["cancel"] = (f"it opens or closes below {result.plan['stop']:,.2f}, or results come within "
                         f"{config['rules']['signals']['results_blackout_sessions']} sessions")
    return out


def requests_shown(store: Store) -> list[dict]:
    """Your recent fake orders, newest first, with the entry price of any that are waiting for one."""
    return records(store, "select symbol, side, qty, status, note, created_at, entry, trigger_when, term from paper_requests r "
                   "left join paper_triggers t on t.id = r.id left join paper_terms k on k.id = r.id where side not in ('chart', 'cancel') order by created_at desc limit 30",
                   "symbol side qty status note created_at entry trigger_when term")


def portfolio(store: Store, config: dict, market, cutoff) -> dict:
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    nifty = dict((r[0], r[4]) for r in bars(store, market.benchmark, cutoff, 400))
    sector_of = market.shared()["sector_of"]
    desks = []
    for desk in broker.accounts(config):
        state, held = broker.account(store, desk, config), broker.positions(store, desk)
        curve = store.query("select date, value from paper_equity where desk = ? order by date", desk)
        base = next((nifty[d] for d, _ in curve if d in nifty), None)
        total = state["cash"] + sum(p["qty"] * p["last"] for p in held.values())
        by_sector = {}
        for symbol, p in held.items():
            key = sector_of.get(symbol, "unknown")
            by_sector[key] = by_sector.get(key, 0) + p["qty"] * p["last"]
        desks.append({
            "desk": desk, "value": total, "start": start, "cash": state["cash"], "charges": broker.charges_paid(store, desk), "halted": bool(state["halted_on"]),
            "curve": [{"date": d, "value": v, "nifty": start * nifty[d] / base if base and d in nifty else None}
                      for d, v in curve],
            "holdings": [{"symbol": s, "qty": p["qty"], "entry": p["entry"], "last": p["last"], "stop": p["stop"],
                          "target": p["target"] if math.isfinite(p["target"]) else None, "day": p["day"], "pnl": p["qty"] * (p["last"] - p["entry"]), "term": manual.label(store, config, desk, s)}
                         for s, p in held.items()],
            "waiting": records(store, "select symbol, signal_day, score from paper_orders where desk = ? and "
                               "status = 'waiting' order by score desc", "symbol signal_day score", desk),
            "sectors": by_sector,
        })
    mine = desks[-1]
    mine["requests"] = requests_shown(store)
    mine["waiting"] = [r for r in mine["requests"] if r["status"] == "waiting"]
    strategy_desks = strategies_daily.desks(config)                                      # they have their own pages
    held = sorted({h["symbol"] for d in desks if d["desk"] not in strategy_desks for h in d["holdings"]})
    matrix = []
    if len(held) > 1:
        series = [dict((r[0], r[4]) for r in bars(store, s, cutoff, 61)) for s in held]
        days = sorted(set.intersection(*(set(s) for s in series)))
        if len(days) > 20:
            moves = np.array([np.diff(np.log([s[d] for d in days])) for s in series])
            matrix = np.nan_to_num(np.corrcoef(moves)).round(2).tolist()
    return {"desks": desks, "correlation": {"symbols": held if matrix else [], "matrix": matrix}}


def performance(store: Store, data_dir: Path) -> dict:
    trades = records(store, "select desk, symbol, entry_day, exit_day, qty, entry, exit, why, pnl from paper_trades "
                     "order by exit_day", "desk symbol entry_day exit_day qty entry exit why pnl")
    forecasts = records(store, """select f.desk, f.symbol, f.p_target, t.why from paper_forecasts f
        join paper_orders o on (o.desk, o.symbol, o.signal_day) = (f.desk, f.symbol, f.signal_day)
        join paper_trades t on t.desk = f.desk and t.symbol = f.symbol and t.entry_day > f.signal_day
        qualify row_number() over (partition by f.desk, f.symbol, f.signal_day order by t.entry_day) = 1""",
                        "desk symbol p_target why")
    reports = {}
    for kind in ("calibration", "backtest", "intraday"):
        if found := sorted(data_dir.glob(f"{kind}-*.txt")):
            reports[kind] = found[-1].read_text(encoding="utf-8", errors="replace")[:20000]
    intraday = records(store, "select day, symbol, qty, entry, exit, why, pnl from intraday_trades order by day, entry_at",
                       "day symbol qty entry exit why pnl")
    return {"trades": trades, "forecasts": forecasts, "intraday": intraday, "reports": reports}


def health(store: Store, config: dict, now: datetime) -> list[dict]:
    rows = []
    for dataset, as_of, status, message in store.query("select dataset, as_of, status, message from data_health"):
        rows.append({"name": dataset, "updated": as_of, "status": status, "message": message})
    counts = {}
    for row in rows:
        kind = "daily prices" if row["name"].startswith("day:") else "minute prices" if row["name"].startswith("minute:") else None
        if kind:
            found = counts.setdefault(kind, {"ok": 0, "stale": 0, "broken": 0, "updated": row["updated"]})
            found[row["status"]] = found.get(row["status"], 0) + 1
    out = []
    for kind, found in counts.items():
        bad = found["stale"] + found["broken"]
        out.append({"name": kind, "status": "ok" if not bad else "attention", "updated": found["updated"],
                    "message": f"{found['ok']} fine, {found['stale']} old, {found['broken']} broken"})
    for name, table, days, blocks in (("world series", "global_series", 5, "global score"),
                                      ("fund flows", "flows", 5, "flows score"),
                                      ("economic releases", "macro_releases", 60, "India macro score"),
                                      ("news checks", "checks", 3, "news score and red flags"),
                                      ("company figures", "fundamentals", 450, "fundamentals score, long-term screen"),
                                      ("shareholding", "shareholding", 140, "ownership score")):
        newest = store.query(f"select max(published_at) from {table}")[0][0]
        status = "missing" if not newest else "ok" if utc(now) - newest <= timedelta(days=days) else "old"
        out.append({"name": name, "status": status, "updated": newest, "message": f"used for: {blocks}"})
    return out


def levels_result(data_dir: Path) -> str | None:
    try:
        return (data_dir / "levels_test.txt").read_text(encoding="utf-8")
    except OSError:
        return None


def analyse(store: Store, config: dict, symbols: list[str], now: datetime, sim=None) -> tuple[dict, object]:
    """Stock pages for any symbols with stored prices, built the same way as the picks' pages."""
    cutoff = utc(now)
    market, checked = screen.prepare(store, config, "swing", now, extra=symbols)
    sim = sim or simulator.Simulator(store, config, cutoff)
    pages = {}
    for symbol in symbols:
        if symbol in market.bars:
            pages[f"stock_{symbol}"] = stock(store, config, market, sim,
                                             screen.evaluate(market, symbol, "swing", checked[symbol]), cutoff)
    return clean(pages), sim


def opened_lately(store: Store, cutoff, days: int = 7, most: int = 20) -> list[str]:
    """Stocks whose page was opened in the app in the last days, newest first."""
    return [r[0] for r in store.query("select symbol from paper_requests where side = 'chart' and created_at between ? and ? "
                                      "group by symbol order by max(created_at) desc limit ?", cutoff - timedelta(days=days), cutoff, most)]


def pairs_page(store: Store, market, data_dir: Path, now: datetime) -> dict:
    """Worked out once a quarter and kept, as the finished quarters do not change."""
    end = pairs.last_quarter_end(now.astimezone(IST).date())
    saved = data_dir / "pairs.json"
    try:
        kept = json.loads(saved.read_text(encoding="utf-8"))
        if kept.get("quarter_end") == str(end):
            return kept
    except (OSError, ValueError):
        pass
    names = [*market.pool, market.benchmark]
    marks = ",".join("?" * len(names))
    frame = store.db.execute(f"select date, symbol, close from candles_day where symbol in ({marks}) and date > ? "
                             "and date <= ? and published_at <= ?",
                             [*names, end - timedelta(days=800), end, utc(now)]).df()
    closes = frame.pivot_table(index="date", columns="symbol", values="close")
    closes.index = pd.to_datetime(closes.index)
    found = pairs.find(closes, market.benchmark, end)
    if not found:
        return {"quarter_end": str(end), "stocks": 0}
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(found), encoding="utf-8")
    return found


def latest_news(store: Store, cutoff) -> list[dict]:
    return records(store, "select published_at, symbol, title, url, tone, importance from news_items where "
                   "published_at <= ? order by published_at desc limit 60", "date symbol title url tone importance", cutoff)


def build(store: Store, config: dict, now: datetime, data_dir: Path, say=print) -> dict:
    cutoff = utc(now)
    say("Publishing: running the screens")
    market, results = screen.scan(store, config, "swing", now)
    if market.benchmark not in market.bars:
        raise ValueError("no Nifty prices stored")
    mood = market.shared()["regime"]
    sim = simulator.Simulator(store, config, cutoff)
    book = portfolio(store, config, market, cutoff)
    ideas = [r for r in results if r.status in ("signal", "watch")]
    ideas = [r for r in ideas if r.status == "signal"] + [r for r in ideas if r.status == "watch"][:10]
    # good news goes first, but only among those that passed or did not pass alike; the sort keeps score order
    ideas.sort(key=lambda r: (r.status != "signal", -max(0, market.news().stock(r.symbol)["points"])))
    held = {h["symbol"] for d in book["desks"] for h in d["holdings"]} | {w["symbol"] for d in book["desks"] for w in d["waiting"]}
    held &= set(market.bars)
    extra = [r for r in results if r.symbol in held and r not in ideas]
    documents, cards = {}, []
    say(f"Publishing: {len(ideas) + len(extra)} stock pages")
    for result in ideas + extra:
        page = stock(store, config, market, sim, result, cutoff)
        documents[f"stock_{result.symbol}"] = page
        if result in ideas:
            base = (page.get("sim") or {}).get("variants", {}).get("same_mood", {})
            cards.append({k: page.get(k) for k in ("symbol", "name", "status", "score", "missing", "plan", "qty", "risk_rs",
                                                    "unchecked", "against")} | base |
                         {"spark": [b[4] for b in page["bars"][-60:]], "levels": page["chart_levels"]} |
                         {"passes": (page.get("sim") or {}).get("passes"), "news": market.news().tag(result.symbol)})
    # stocks you opened lately keep their page: writing everything afresh would otherwise remove it
    if opened := [s for s in opened_lately(store, cutoff) if f"stock_{s}" not in documents]:
        say(f"Publishing: {len(opened)} more pages opened in the app")
        documents |= analyse(store, config, opened, now, sim)[0]
    try:
        _, long_term = screen.scan(store, config, "long_term", now)
        long_ideas = [{"symbol": r.symbol, "status": r.status, "score": r.total, "against": r.reasons}
                      for r in long_term if r.status in ("signal", "watch")][:20]
    except ValueError:
        long_ideas = []
    rejected = [{"symbol": r.symbol, "status": r.status, "why": (r.reasons or ["?"])[0]}
                for r in results if r.status in ("rejected", "vetoed", "blocked")]
    signals = sum(r.status == "signal" for r in results)
    words = {"up": "Markets are rising", "down": "Markets are falling", "sideways": "Markets are moving sideways",
             "panic": "Markets are in panic"}
    headline = f"{words.get(mood, 'Market mood is unknown')}, and {signals} swing idea{'' if signals == 1 else 's'} passed."
    if signals:
        passing = sum(bool(c["passes"]) for c in cards if c["status"] == "signal")
        headline += f" The simulator passes {passing} of them."
    flows = records(store, "select date, category, arg_max(net, published_at) from flows where published_at <= ? "
                    "and category in ('FII', 'DII') and date >= ? group by date, category order by date",
                    "date category net", cutoff, now.date() - timedelta(days=45))
    events = records(store, "select date, symbol, type from events where date >= ? and published_at <= ? order by date limit 15",
                     "date symbol type", now.date(), cutoff)
    quadrant = sector_quadrant(market)
    globe = world(store, cutoff)
    strategy_board = board.build(store, config, book, data_dir)
    # the pattern strategies have their own screen, so portfolio and today keep the other accounts
    book = book | {"desks": [d for d in book["desks"] if d["desk"] not in strategies_daily.desks(config)]}
    documents |= {
        "today": {"as_of": now, "prices_up_to": market.bars[market.benchmark]["date"][-1], "headline": headline,
                  "mood": mood, "inputs": market.shared()["regime_inputs"], "paused": control.paused(),
                  "desks": [{"desk": d["desk"], "value": d["value"], "start": d["start"], "charges": d["charges"], "holdings": len(d["holdings"]),
                             "waiting": len(d["waiting"]), "halted": d["halted"]} for d in book["desks"]],
                  "near_stop": [h for d in book["desks"] for h in d["holdings"] if h["last"] <= h["stop"] * 1.02],
                  "events": events, "flows": flows, "world": globe, "sectors": quadrant},
        "ideas": {"ideas": cards, "rejected": rejected, "long_term": long_ideas},
        "portfolio": book,
        "industries": {"as_of": now, "stocks": industry_list(store, cutoff, {r.symbol: r.total for r in results})},
        "strategies": strategy_board,
        # every stock that can be fake bought: its last close and name
        "symbols": {"rows": stock_list(store, cutoff), "flags": flags.flagged(store, config, cutoff)},
        "performance": performance(store, data_dir) | {"learning": learn.scorecard(store, config, data_dir)},
        "macro": {"releases": records(store, "select indicator, period, arg_max(value, published_at) from macro_releases "
                                      "where published_at <= ? group by indicator, period order by indicator, period",
                                      "indicator period value", cutoff),
                  "events": events,
                  "news": latest_news(store, cutoff)},
        "pairs": pairs_page(store, market, data_dir, now),
        "watch": watch.document(store, now) | {"as_of": now.isoformat()},
        "report_reads": reading.document() | {"as_of": now.isoformat()},
        "buys": snapshots.document(store) | {"as_of": now.isoformat()},
        "health": {"sources": health(store, config, now), "reports": reports.needed(store, now.date())},
        "settings": {"levels_test": levels_result(data_dir), "paused": control.paused(), "version": config["version"], "risk": config["rules"]["risk"],
                     "desks": config["rules"]["desks"],
                     "costs": config["costs"], "slippage_pct": config["backtest"]["slippage_pct"],
                     "push_key": push.public_key(data_dir), "cash": config["rules"]["risk"]["starting_cash_per_desk"]},
    }
    return clean(documents)


def write_pages(pages: dict, folder: Path) -> None:
    """Add or replace single documents, leaving the rest as they are."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in pages.items():
        (folder / f"{name}.json").write_text(json.dumps(data, separators=(",", ":"), default=str), encoding="utf-8")


def write(documents: dict, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("stock_*.json"):
        old.unlink()
    for name, data in documents.items():
        (folder / f"{name}.json").write_text(json.dumps(data, separators=(",", ":"), default=str), encoding="utf-8")
