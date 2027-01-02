"""Replays recorded days, and watches the market live with fake money.

Live bars are Kite's one-minute candles, asked for again each minute, so a dropped connection
or a missed minute repairs itself on the next round. No order is ever sent.
"""

import time as timer
from datetime import date, datetime, timedelta, timezone

from engine import control
from engine.alerts import telegram
from engine.ingest import candles, instruments
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import impact
from engine.kite import KiteError, SessionExpired
from engine.paper import manual
from engine.paper.broker import previous_session
from engine.regime import history as regime_history
from engine.screeners.market import Market
from engine.screeners.screen import vetoes
from engine.strategies import candles as candle_signals, shapes

from .desk import MINUTE, chart, clock, run_day

BAR = ("ts", "open", "high", "low", "close", "volume")


def india(stored: datetime) -> datetime:
    return stored.replace(tzinfo=timezone.utc).astimezone(IST)


def day_bars(store: Store, symbols: list[str], day: date) -> dict[str, list[dict]]:
    """One day's minute bars, with India times. Stored times are UTC."""
    if not symbols:
        return {}
    start = utc(datetime.combine(day, clock("00:00"), IST))
    rows = store.query(f"select symbol, {', '.join(BAR)} from candles_minute where ts >= ? and ts < ? "
                       f"and symbol in ({', '.join('?' * len(symbols))}) order by symbol, ts",
                       start, start + timedelta(days=1), *symbols)
    out = {}
    for symbol, ts, *rest in rows:
        out.setdefault(symbol, []).append(dict(zip(BAR, [india(ts), *rest])))
    return out


def earlier(store: Store, symbols: list[str], day: date, config: dict) -> dict[str, dict]:
    """Yesterday's close and the usual volume in the opening range, from days before `day` only."""
    settings, rules = config["intraday"], config["rules"]["desks"]["intraday"]
    if not symbols:
        return {}
    marks = ", ".join("?" * len(symbols))
    # only yesterday's close will do: an older one would invent a gap
    previous = previous_session(day, set(config["data"]["holidays"]))
    last = store.query(f"select symbol, arg_max(close, date), arg_max(high, date) from candles_day where date < ? "
                       f"and date >= ? and symbol in ({marks}) group by symbol", day, previous, *symbols)
    closes, highs = {r[0]: r[1] for r in last}, {r[0]: r[2] for r in last}
    opens = clock(settings["market_open"])
    first = opens.hour * 60 + opens.minute - 330   # stored in UTC, India is 5:30 ahead
    since = utc(datetime.combine(day - timedelta(days=settings["volume_days"] * 2), opens, IST))
    until = utc(datetime.combine(day, clock("00:00"), IST))
    rows = store.query(f"""select symbol, cast(ts as date) d, sum(volume) from candles_minute
        where ts >= ? and ts < ? and symbol in ({marks})
        and hour(ts) * 60 + minute(ts) >= ? and hour(ts) * 60 + minute(ts) < ?
        group by symbol, d order by symbol, d desc""",
                       since, until, *symbols, first, first + rules["opening_range_minutes"])
    volumes = {}
    for symbol, _, total in rows:
        if len(volumes.setdefault(symbol, [])) < settings["volume_days"]:
            volumes[symbol].append(total)
    back = config["strategies"]["levels"]["intraday"]["daily_days"]
    daily = {}
    for symbol, high in store.query(f"select symbol, high from candles_day where date < ? and date >= ? "
                                    f"and symbol in ({marks}) order by symbol, date",
                                    day, day - timedelta(days=back * 3 // 2), *symbols):
        daily.setdefault(symbol, []).append(high)
    peaks = {s: sorted({h[k] for k in range(5, len(h) - 5) if h[k] == max(h[k - 5:k + 6])}) for s, h in daily.items()}
    return {s: {"close": closes[s], "high": highs[s], "volume": sum(v) / len(v), "peaks": peaks.get(s, [])}
            for s, v in volumes.items()
            if s in closes and len(v) >= settings["min_volume_days"]}


def pool(store: Store) -> list[str]:
    return [r[0] for r in store.query("select symbol from pools where pool = 'intraday' order by rank")]


def allowed(store: Store, config: dict, symbols: list[str], day: date) -> list[str]:
    """Leave out stocks with a vetoing event, bad news or results close by, as known before that day's open."""
    market = Market(store, config, datetime.combine(day, clock(config["intraday"]["market_open"]), IST))
    return [s for s in symbols if not vetoes(market, s, "swing")[0] and not market.news().blocks(s)]


def equity(store: Store, config: dict, day: date) -> float:
    past = store.query("select coalesce(sum(pnl), 0) from intraday_trades where day < ?", day)[0][0]
    return config["rules"]["risk"]["starting_cash_per_desk"] + past


def strategy_equity(store: Store, config: dict, name: str, day: date) -> float:
    past = store.query("select coalesce(sum(pnl), 0) from intraday_strategy_trades where strategy = ? and day < ?", name, day)
    return config["rules"]["risk"]["starting_cash_per_desk"] + past[0][0]


def record(store: Store, name: str, title: str, today: date, result: dict, now: datetime, say) -> None:
    for symbol, p in result["open"].items():
        telegram.once(store, f"in-{name}-{today}-{symbol}", f"[Intraday] {title}: fake buy {p['qty']} {symbol} at {p['entry']:,.2f}, "
                      f"stop {p['stop']:,.2f}, target {p['target']:,.2f}", now, say=say)
    for t in result["trades"]:
        telegram.once(store, f"out-{name}-{today}-{t['symbol']}", f"[Intraday] {title}: fake sell {t['symbol']} at {t['exit']:,.2f} "
                      f"({t['why']}), result Rs {t['pnl']:+,.0f}", now, say=say)
    store.query("delete from intraday_strategy_trades where strategy = ? and day = ?", name, today)
    store.put("intraday_strategy_trades", [{k: v for k, v in t.items() if k not in ("stop", "target")} |
                                           {"strategy": name, "day": today, "entry_at": utc(t["entry_at"]),
                                            "exit_at": utc(t["exit_at"])} for t in result["trades"]])


def replay(store: Store, config: dict, first: date, last: date, now: datetime, say=print, kind: str = "orb") -> list[str]:
    """Run recorded days one after another. Nothing is saved."""
    moods = regime_history.build(store, config, utc(now))
    symbols = pool(store)
    since = utc(datetime.combine(first, clock("00:00"), IST))
    until = utc(datetime.combine(last + timedelta(days=1), clock("00:00"), IST))
    days = [r[0] for r in store.query("select distinct cast(ts as date) from candles_minute where ts >= ? and ts < ? "
                                      "order by 1", since, until)]
    if not days:
        raise ValueError("no minute prices stored for those dates")
    money = start = config["rules"]["risk"]["starting_cash_per_desk"]
    trades, halted, peak, fall = [], 0, money, 0.0
    for day in days:
        known = sorted(d for d in moods if d < day)
        result = run_day(day_bars(store, allowed(store, config, symbols, day), day),
                         earlier(store, symbols, day, config), config, money, moods[known[-1]] if known else None,
                         kind=kind)
        money += result["pnl"]
        peak, fall = max(peak, money), min(fall, money / max(peak, money) - 1)
        halted += bool(result["halted"])
        trades += [t | {"day": day} for t in result["trades"]]
    wins = sum(t["pnl"] > 0 for t in trades)
    fees = sum(t["charges"] for t in trades)
    lines = [f"Intraday replay, {days[0]} to {days[-1]} ({len(days)} days). Fake money, nothing saved.",
             f"Trades {len(trades)}, won {100 * wins / len(trades) if trades else 0:.0f}%, result Rs {money - start:+,.0f} "
             f"({100 * (money / start - 1):+.1f}%), charges Rs {fees:,.0f}, largest fall {100 * fall:.1f}%, "
             f"days halted {halted}."]
    reasons = {}
    for t in trades:
        reasons[t["why"]] = reasons.get(t["why"], 0) + 1
    lines.append("Exits: " + (", ".join(f"{k} {v}" for k, v in reasons.items()) or "none"))
    lines += [f"  {t['day']} {t['symbol']}: {t['qty']} at {t['entry']:,.2f} ({t['entry_at']:%H:%M}), "
              f"{t['why']} at {t['exit']:,.2f} ({t['exit_at']:%H:%M}), Rs {t['pnl']:+,.0f}" for t in trades[-15:]]
    return lines


def live(store: Store, client, config: dict, clock_now=lambda: datetime.now(IST), sleep=timer.sleep, say=print,
         show=lambda found: None) -> int:
    """Watch today's session until the forced exit. Needs the owner's Kite sign-in."""
    settings, rules = config["intraday"], config["rules"]["desks"]["intraday"]
    today = clock_now().date()
    if today.weekday() >= 5 or str(today) in config["data"]["holidays"]:
        say("The market is closed today.")
        return 0
    symbols = allowed(store, config, pool(store), today)
    before = earlier(store, symbols, today, config)
    if not before:
        raise ValueError("yesterday's prices are not stored; run: tr fetch daily and tr fetch minute")
    moods = regime_history.build(store, config, utc(clock_now()))
    mood = moods[max(moods)] if moods else None
    listed = instruments.all_nse(client)
    tokens = {symbol: listed[symbol]["instrument_token"] for symbol in before if symbol in listed}
    start = datetime.combine(today, clock(settings["setup_ready"]), IST)
    end = datetime.combine(today, clock(rules["exit_at"]), IST) + 2 * MINUTE
    bars, watch, broken = {}, list(tokens), 0
    say(f"Intraday desk: fake money, {len(watch)} stocks, market mood {mood or 'unknown'}.")
    while True:
        now = clock_now()
        if now < start:
            sleep((start - now).total_seconds())
            continue
        try:
            for symbol in watch:
                got = client.candles(tokens[symbol], "minute", f"{today} 09:00:00", f"{now:%Y-%m-%d %H:%M}:00")
                bars[symbol] = candles.parse(got)
            broken = 0
        except SessionExpired:
            broken += 1
            telegram.once(store, f"intraday-session-{today}", "Intraday desk: please sign in: kite auth login", now, say=say)
            say("Waiting for your Kite sign-in.")
        except KiteError as error:
            broken += 1
            say(f"  connection problem ({broken}): {error}")
            if broken == 5:
                telegram.once(store, f"intraday-broken-{today}", "Intraday desk cannot get prices.", now, say=say)
        telegram.commands(say=say)
        watch_holdings(store, client, config, {s: r["instrument_token"] for s, r in listed.items()}, now, say=say)
        if broken == 0 and bars and not control.paused():
            # entries are taken only for minutes that were watched with signals on
            store.put("intraday_watch", [{"day": today, "minute": utc(now.replace(second=0, microsecond=0))}])
        seen = [india(r[0]) for r in store.query("select minute from intraday_watch where day = ?", today)]
        limit = timedelta(minutes=settings["heartbeat_minutes"])
        result = run_day(bars, before, config, equity(store, config, today), mood, now=now,
                         watched=lambda m: any(timedelta(0) <= s - m <= limit for s in seen))
        if len(watch) > settings["max_watched"] and result["candidates"]:
            watch = sorted(result["candidates"], key=lambda s: -result["candidates"][s]["relative_volume"])
            watch = watch[: settings["max_watched"]]
            bars = {s: bars[s] for s in watch}
        report(store, today, result, now, say)
        show(with_news(ideas(config, bars, result, now, before), impact.Reader(store, utc(now))))
        for name, strategy in config["strategies"]["intraday"].items():
            other = run_day(bars, before, config, strategy_equity(store, config, name, today), mood, now=now, kind=name,
                            watched=lambda m: any(timedelta(0) <= s - m <= limit for s in seen))
            record(store, name, strategy["name"], today, other, now, say)
        if now >= end:
            break
        sleep(max(1, settings["poll_seconds"] - (clock_now() - now).total_seconds()))
    say(f"Intraday done: {len(result['trades'])} fake trades, Rs {result['pnl']:+,.0f}.")
    return 0


def five_minute(bars: list[dict]) -> list[list]:
    """Today's candles in 5-minute steps: [India clock time as seconds, open, high, low, close, volume]."""
    out = []
    for b in bars:
        moment = b["ts"].replace(minute=b["ts"].minute - b["ts"].minute % 5, second=0, tzinfo=timezone.utc)
        key = int(moment.timestamp())    # the chart draws these as they read on an India clock
        if out and out[-1][0] == key:
            row = out[-1]
            row[2], row[3], row[4], row[5] = max(row[2], b["high"]), min(row[3], b["low"]), b["close"], row[5] + b["volume"]
        else:
            out.append([key, b["open"], b["high"], b["low"], b["close"], b["volume"]])
    return out


def group(five: list[list], minutes: int) -> list[list]:
    """5-minute candles joined into longer ones."""
    out = []
    for key, open_, high, low, close, volume in five:
        start = key - key % (minutes * 60)
        if out and out[-1][0] == start:
            row = out[-1]
            row[2], row[3], row[4], row[5] = max(row[2], high), min(row[3], low), close, row[5] + volume
        else:
            out.append([start, open_, high, low, close, volume])
    return out


def today_shapes(config: dict, five: list[list]) -> list[dict]:
    """Patterns on today's finished 5-minute candles."""
    done = five[:-1]          # the last one may still be forming
    if not done:
        return []
    times, high, low, close = ([r[k] for r in done] for k in (0, 2, 3, 4))
    return shapes.read(times, high, low, close, shapes.usual_range(high, low),
                       config["strategies"]["levels"]["intraday"]["pivot"], config["strategies"]["levels"]["shapes"])


def today_candles(five: list[list]) -> list[dict]:
    done = five[:-1]
    if not done:
        return []
    times, opens, high, low, close = ([r[k] for r in done] for k in (0, 1, 2, 3, 4))
    return candle_signals.read(times, opens, high, low, close, shapes.usual_range(high, low))


def ideas(config: dict, bars: dict, result: dict, now: datetime, before: dict) -> dict:
    """Today's candidates with entry, stop and target read from the chart (D31)."""
    rules = config["rules"]["desks"]["intraday"]
    out = []
    for symbol, found in result["candidates"].items():
        closed = [b for b in bars.get(symbol, []) if b["ts"] + MINUTE <= now]
        if not closed:
            continue
        last, after = closed[-1]["close"], [b for b in closed if b["ts"] >= found["from"]]
        # after a breakout the levels stay as they stood when it happened
        known = closed
        for k, b in enumerate(closed):
            if b["ts"] >= found["from"] and b["close"] > chart(closed[:k], found, before.get(symbol, {}), config)[0]:
                known = closed[:k]
                break
        entry, stop, target, pattern = chart(known, found, before.get(symbol, {}), config)
        state = ("below the stop" if last <= stop else "above the range" if last > entry else "waiting")
        out.append({"symbol": symbol, "buy_above": entry, "stop": stop, "target": target, "price": last,
                    "state": state, "pattern": pattern, "gap_pct": found["gap_pct"], "relative_volume": found["relative_volume"],
                    "bars5": five_minute(closed), "shapes": today_shapes(config, five_minute(closed)),
                    "candles": today_candles(five_minute(closed))})
    out.sort(key=lambda i: (i["state"] != "above the range", i["state"] != "waiting", -i["relative_volume"]))
    return {"as_of": now.isoformat(), "date": str(now.date()), "no_entry_after": rules["no_entry_after"],
            "exit_at": rules["exit_at"], "ideas": out[:25]}


def with_news(found: dict, news: impact.Reader) -> dict:
    """Each idea with its news tag; good news goes higher among those in the same state."""
    for idea in found["ideas"]:
        idea["news"] = news.tag(idea["symbol"])
    order = ("above the range", "waiting", "below the stop")
    found["ideas"].sort(key=lambda i: (order.index(i["state"]), -max(0, i["news"]["points"])))
    return found


def watch_holdings(store: Store, client, config: dict, tokens: dict, now: datetime, say=print) -> None:
    """Warn once a day when a fake holding nears or reaches its stop or target."""
    today = now.date()
    for desk, symbol, stop, target in store.query("select desk, symbol, stop, target from paper_positions"):
        if symbol not in tokens:
            continue
        try:
            bars = candles.parse(client.candles(tokens[symbol], "minute", f"{today} 09:00:00", f"{now:%Y-%m-%d %H:%M}:00"))
        except KiteError:
            continue
        if not bars:
            continue
        price = bars[-1]["close"]
        found = None if not stop else ("stop", f"{symbol} is at {price:,.2f}, at or below your stop {stop:,.2f}") if price <= stop else \
                ("near", f"{symbol} is at {price:,.2f}, close to your stop {stop:,.2f}") if price <= stop * 1.01 else \
                ("target", f"{symbol} is at {price:,.2f}, at or above your target {target:,.2f}") if price >= target else None
        if found:
            telegram.once(store, f"hold-{today}-{desk}-{symbol}-{found[0]}", f"[{manual.label(store, config, desk, symbol)}] {found[1]} ({desk} account).", now,
                          say=say, path=f"stock/{symbol}")


def report(store: Store, today: date, result: dict, now: datetime, say) -> None:
    for symbol, p in result["open"].items():
        telegram.once(store, f"in-{today}-{symbol}", f"[Intraday] Fake buy {p['qty']} {symbol} at {p['entry']:,.2f}, "
                      f"stop {p['stop']:,.2f}, target {p['target']:,.2f}", now, say=say)
    for t in result["trades"]:
        telegram.once(store, f"out-{today}-{t['symbol']}", f"[Intraday] Fake sell {t['symbol']} at {t['exit']:,.2f} ({t['why']}), "
                      f"result Rs {t['pnl']:+,.0f}", now, say=say)
    if result["halted"]:
        telegram.once(store, f"halt-{today}", f"Intraday desk stopped for today: {result['halted']}.", now, say=say)
    store.query("delete from intraday_trades where day = ?", today)
    store.put("intraday_trades", [{k: v for k, v in t.items() if k not in ("stop", "target")} |
                                  {"day": today, "entry_at": utc(t["entry_at"]), "exit_at": utc(t["exit_at"])}
                                  for t in result["trades"]])
