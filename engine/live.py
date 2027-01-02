"""Live prices during market hours, for your fake account and the app's charts.

Reads quotes from Kite (read only), fills your own fake orders at them and publishes a small
"live" document the app re-reads every few seconds. No order is ever sent.
"""

import json
import math
import time as timer
from datetime import date, datetime, time, timedelta
from pathlib import Path

from engine.alerts import telegram
from engine.ingest import candles, instruments, run, sectors
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.intraday import runner
from engine.news import inbox, reading, watch as headlines
from engine.kite import KiteError
from engine.paper import broker, manual, morning, snapshots
from engine.publish import cloud, documents


def market_open(config: dict, now: datetime) -> bool:
    now = now.astimezone(IST)
    settings = config["paper"]
    return (now.weekday() < 5 and str(now.date()) not in config["data"]["holidays"]
            and time.fromisoformat(settings["market_opens_at"]) <= now.time()
            <= time.fromisoformat(settings["live"]["market_closes_at"]))


def symbols(store: Store, data_dir: Path) -> list[str]:
    """Stocks with a page in the app, plus anything held or asked for."""
    found = {p.stem.removeprefix("stock_") for p in (data_dir / "publish").glob("stock_*.json")}
    found |= {r[0] for r in store.query("select symbol from paper_positions union "
                                        "select symbol from paper_requests where status = 'waiting'")}
    try:
        found |= {i["symbol"] for i in intraday_ideas(data_dir)["ideas"]}
    except (OSError, ValueError, KeyError):
        pass
    return sorted(found)


def intraday_ideas(data_dir: Path) -> dict:
    return json.loads((data_dir / "publish" / "intraday.json").read_text(encoding="utf-8"))


def quotes(client, wanted: list[str]) -> dict:
    out = {}
    for start in range(0, len(wanted), 200):
        reply = client.ohlc([f"NSE:{s}" for s in wanted[start:start + 200]])
        rows = reply.get("data", reply) if isinstance(reply, dict) else {}
        for key, row in rows.items():
            day = (row or {}).get("ohlc") or {}
            last = (row or {}).get("last_price")
            if last and day.get("open"):
                out[key.split(":", 1)[-1]] = {"last": last, "open": day["open"], "high": max(day["high"], last),
                                              "low": min(day["low"], last), "prev": day.get("close")}
    return out


def document(store: Store, config: dict, prices: dict, now: datetime) -> dict:
    desk = config["paper"]["my_desk"]
    state, held = broker.account(store, desk, config), broker.positions(store, desk)
    requests = documents.requests_shown(store)
    return {"as_of": now.astimezone(IST).isoformat(), "date": str(now.astimezone(IST).date()), "prices": prices,
            "mine": {"cash": state["cash"], "charges": broker.charges_paid(store, desk), "value": state["cash"] + sum(p["qty"] * p["last"] for p in held.values()),
                     "holdings": [{"symbol": s, "qty": p["qty"], "entry": p["entry"], "last": p["last"], "stop": p["stop"],
                                   "target": p["target"] if math.isfinite(p["target"]) else None, "day": p["day"], "pnl": p["qty"] * (p["last"] - p["entry"]),
                                   "term": manual.label(store, config, desk, s)} for s, p in held.items()],
                     "requests": requests}}


def send(name: str, data: dict, data_dir: Path, say=print) -> None:
    try:
        publish(data, data_dir, name=name)
    except (cloud.CloudError, OSError) as error:
        say(f"  {name} not sent online: {error}")


def publish(data: dict, data_dir: Path, request=cloud.call, name: str = "live") -> None:
    body = json.dumps(data, default=str)
    (data_dir / "publish").mkdir(parents=True, exist_ok=True)
    (data_dir / "publish" / f"{name}.json").write_text(body, encoding="utf-8")
    if cloud.settings():
        request("POST", "documents?on_conflict=name", [{"name": name, "data": json.loads(body), "updated_at": data["as_of"]}],
                "resolution=merge-duplicates,return=minimal")


_SIM = {}
_TOKENS = {}
_READ: dict = {}      # when each stock's patterns were last read
AT_ONCE = 3   # chart pages built in one round, so prices are never held up for long


def chart_pages(store: Store, config: dict, data_dir: Path, now: datetime, say=print, request=cloud.call, also=()) -> None:
    """Build the pages asked for in the app, and those of today's intraday ideas."""
    today = now.astimezone(IST).date()
    asked = [r[0] for r in store.query("select distinct symbol from paper_requests where side = 'chart' and status = 'waiting'")]
    try:
        ideas = [i["symbol"] for i in intraday_ideas(data_dir)["ideas"]]
    except (OSError, ValueError, KeyError):
        ideas = []
    folder = data_dir / "publish"
    missing = [s for s in ideas if not (folder / f"stock_{s}.json").is_file()]
    wanted = list(dict.fromkeys([*also, *asked, *missing]))[:AT_ONCE]
    if not wanted:
        return
    try:
        pages, _SIM[today] = documents.analyse(store, config, wanted, now, _SIM.get(today))
        for name, page in pages.items():
            publish(page | {"as_of": now.astimezone(IST).isoformat()}, data_dir, request, name=name)
    except (ValueError, KeyError, ZeroDivisionError, cloud.CloudError, OSError) as error:
        say(f"  chart page for {', '.join(wanted)} failed: {error}")
    for symbol in wanted:
        store.query("update paper_requests set status = 'done' where side = 'chart' and symbol = ?", symbol)


def followed(store: Store, data_dir: Path, now: datetime) -> list[str]:
    """Stocks whose patterns are kept up to date: held, on the ideas list, or opened today."""
    start = utc(datetime.combine(now.astimezone(IST).date(), time.min, IST))
    found = {r[0] for r in store.query("select symbol from paper_positions union select symbol from paper_requests "
                                       "where side = 'chart' and created_at >= ?", start)}
    try:
        found |= {i["symbol"] for i in json.loads((data_dir / "publish" / "ideas.json").read_text(encoding="utf-8"))["ideas"]}
    except (OSError, ValueError, KeyError):
        pass
    return sorted(found)


def today_pages(store: Store, client, config: dict, data_dir: Path, now: datetime, say=print, request=cloud.call) -> None:
    """Today's candles and patterns.

    Stocks you opened in the last half hour that are not on the intraday list are read every round.
    Everything else you follow is read every few minutes, a few stocks a round so prices are not held up.
    The daily patterns here include today's unfinished candle, so they can still change until the close.
    """
    recent = utc(now - timedelta(minutes=30))
    opened = [r[0] for r in store.query("select symbol from paper_requests where side = 'chart' and created_at >= ? "
                                        "group by symbol order by max(created_at) desc", recent)]
    try:
        listed = {i["symbol"] for i in intraday_ideas(data_dir)["ideas"]}
    except (OSError, ValueError, KeyError):
        listed = set()
    wanted = [s for s in opened if s not in listed][:AT_ONCE]
    every = timedelta(seconds=config["paper"]["live"]["patterns_every_seconds"])
    due = [s for s in followed(store, data_dir, now) if s not in wanted and (s not in _READ or now - _READ[s] >= every)]
    wanted += sorted(due, key=lambda s: _READ[s].timestamp() if s in _READ else 0)[:AT_ONCE]
    if not wanted:
        return
    today = now.astimezone(IST).date()
    try:
        if today not in _TOKENS:
            _TOKENS[today] = {s: r["instrument_token"] for s, r in instruments.all_nse(client).items()}
        for symbol in wanted:
            _READ[symbol] = now            # set first: a stock that fails waits its turn like the rest
            if symbol not in _TOKENS[today]:
                continue
            got = client.candles(_TOKENS[today][symbol], "minute", f"{today - timedelta(days=7)} 09:00:00",
                                 f"{now.astimezone(IST):%Y-%m-%d %H:%M}:00")
            bars = candles.parse(got)
            five = runner.five_minute([b for b in bars if b["ts"].date() == today])
            longer = runner.group(runner.five_minute(bars), 15)   # the last few days, for a pattern big enough to see
            page = {"date": str(today), "as_of": now.astimezone(IST).isoformat(), "bars5": five,
                    "shapes": runner.today_shapes(config, five), "candles": runner.today_candles(five),
                    "m15": {"bars": longer, "shapes": runner.today_shapes(config, longer)}}
            if five:
                forming = [five[0][1], max(r[2] for r in five), min(r[3] for r in five), five[-1][4], sum(r[5] for r in five)]
                daily = snapshots.daily_view(store, config, symbol, today, forming)
                page["daily"] = {"shapes": daily["shapes"], "candles": daily["candles"]}
            publish(page, data_dir, request, name=f"today_{symbol}")
    except Exception as error:      # reading patterns is never worth stopping prices for
        say(f"  today's candles for {', '.join(wanted)} failed: {error}")


def build_asked(store: Store, config: dict, data_dir: Path, now: datetime, say=print, request=cloud.call) -> None:
    """Outside market hours: build the stock pages you opened in the app."""
    try:
        before = headlines.last_check()
        headlines.poll(store, data_dir, now, say=say)
        if headlines.last_check() != before:      # sent even with nothing new, so the app shows it was checked
            send("watch", headlines.document(store, now) | {"as_of": now.astimezone(IST).isoformat()}, data_dir, say=say)
    except Exception as error:
        say(f"  news watcher failed: {error}")
    cloud.pull_orders(store, say=say)
    for _ in range(5):               # a few at a time, so one bad symbol cannot loop for ever
        if not store.query("select count(*) from paper_requests where side = 'chart' and status = 'waiting'")[0][0]:
            return
        chart_pages(store, config, data_dir, now, say=say, request=request)


def news_page(store: Store, data_dir: Path, now: datetime, say=print, request=cloud.call) -> None:
    """Put newly saved news on the Macro and news screen without rebuilding everything."""
    try:
        page = json.loads((data_dir / "publish" / "macro.json").read_text(encoding="utf-8"))
        page |= {"news": documents.latest_news(store, utc(now)), "as_of": now.astimezone(IST).isoformat()}
        publish(page, data_dir, request, name="macro")
    except (cloud.CloudError, OSError, ValueError) as error:
        say(f"  news page not updated: {error}")


def closing_symbols(store: Store, data_dir: Path) -> list[str]:
    """The stocks the app's quick price list holds after the close: both stock pools and everything followed."""
    return sorted(set(symbols(store, data_dir)) | {r[0] for r in store.query("select symbol from pools")})


def other_symbols(store: Store, taken: list[str]) -> list[str]:
    """Every other stock that still trades. Its close goes in a second list, which the app reads less often."""
    rows = store.query("select distinct symbol from candles_day where date >= "
                       "(select max(date) from candles_day) - 15 and symbol in (select symbol from companies)")
    return sorted({r[0] for r in rows} - set(taken))


def last_session(config: dict, now: datetime) -> date:
    """The latest trading day whose market has closed."""
    today, holidays = now.astimezone(IST).date(), set(config["data"]["holidays"])
    closed = now.astimezone(IST).time() >= time.fromisoformat(config["paper"]["live"]["market_closes_at"])
    if closed and today.weekday() < 5 and str(today) not in holidays:
        return today
    return broker.previous_session(today, holidays)


def close_prices(store: Store, client, config: dict, data_dir: Path, now: datetime, say=print, request=cloud.call) -> list[str]:
    """Publish the day's closing prices, marked provisional. Returns the stocks worth telling you about.

    Those are pool or followed stocks with no price. A few small stocks never have one, so the others are only
    returned when more than a tenth of them are missing.

    For screens only: nothing is stored with the candles and no order is filled from them.
    """
    wanted = closing_symbols(store, data_dir)
    prices = quotes(client, wanted)
    if not prices:
        raise KiteError("no closing prices came back")
    session = last_session(config, now)
    stamp = datetime.combine(session, time.fromisoformat(config["paper"]["live"]["market_closes_at"]), IST)
    page = document(store, config, prices, stamp) | {"closing": "provisional", "read_at": now.astimezone(IST).isoformat()}
    mine = page["mine"]
    for h in mine["holdings"]:
        if h["symbol"] in prices:
            new = prices[h["symbol"]]["last"]
            mine["value"] += h["qty"] * (new - h["last"])
            h["last"], h["pnl"] = new, h["qty"] * (new - h["entry"])
    publish(page, data_dir, request)
    rest = other_symbols(store, wanted)
    others = quotes(client, rest)
    publish({"as_of": stamp.isoformat(), "date": str(session), "prices": others}, data_dir, request, name="closes")
    missing, small = [s for s in wanted if s not in prices], [s for s in rest if s not in others]
    say(f"  closing prices for {session}: {len(prices) + len(others)} stocks saved, {len(missing) + len(small)} without a price")
    return missing + (small if len(small) > len(rest) / 10 else [])


def after_close(store: Store, client, config: dict, data_dir: Path, say=print, clock=lambda: datetime.now(IST),
                sleep=timer.sleep, request=cloud.call) -> None:
    """Save the close as the market shuts, then read it again an hour later and say if anything is wrong."""
    now = clock()
    if now.weekday() >= 5 or str(now.date()) in config["data"]["holidays"]:
        return
    check_at = time.fromisoformat(config["paper"]["live"]["check_closing_at"])

    def read() -> str | None:
        try:
            missing = close_prices(store, client, config, data_dir, clock(), say=say, request=request)
        except (KiteError, cloud.CloudError, OSError) as error:
            return f"Closing prices not saved: {error}"
        return f"No closing price for {len(missing)} stocks: {', '.join(missing[:10])}" if missing else None

    first = read()
    if first:
        say(f"  {first}")
    while clock().time() < check_at:
        try:
            build_asked(store, config, data_dir, clock(), say=say)      # pages you open are still built while waiting
        except Exception as error:
            say(f"  opened pages not built: {error}")
        sleep(config["paper"]["live"]["every_seconds"])
    if problem := read():
        telegram.once(store, f"closing-{clock().date()}", problem, clock(), say=say, path="today")
    update_the_rest(store, client, config, clock(), say=say)
    label_the_rest(store, now, say=say)


def label_the_rest(store: Store, now: datetime, say=print) -> None:
    """The industry of stocks outside the pools, which news about an industry needs. Looked up once each."""
    try:
        sectors.update(store, now, say=say, every=True)
        sectors.update(store, now, get=sectors.lookup_industry, say=say, table="industries", column="industry", every=True)
    except (ImportError, OSError) as error:
        say(f"  industries not looked up: {error}")


def update_the_rest(store: Store, client, config: dict, now: datetime, say=print) -> None:
    """Daily candles for the stocks outside the pools, up to the last final one. Never worth stopping a run for."""
    say("Updating the daily candles of every other stock")
    try:
        if failed := run.fetch(store, client, config, now, "allstocks", say=say):
            say(f"  {len(failed)} stocks could not be downloaded: {', '.join(failed[:10])}")
    except (KiteError, ValueError, OSError) as error:
        say(f"  other stocks not updated: {error}")


def tick(store: Store, client, config: dict, data_dir: Path, now: datetime, say=print, request=cloud.call) -> bool:
    """One round. False if the market is shut or prices could not be read."""
    if not market_open(config, now):
        return False
    manual.from_file(store, data_dir)
    cloud.pull_orders(store, say=say)
    try:
        prices = quotes(client, [*symbols(store, data_dir), *headlines.settings()["index_alerts"]])
    except KiteError as error:
        say(f"  live prices: {error}")
        return False
    today = now.astimezone(IST).date()
    for n, line in enumerate(manual.tick(store, config, prices, now, say=say)):
        telegram.once(store, f"live-{today}-{now:%H%M%S}-{n}", line, now, say=say, path="portfolio")
    try:
        publish(document(store, config, prices, now), data_dir, request)
    except (cloud.CloudError, OSError) as error:
        say(f"  live prices not sent online: {error}")
    try:
        if snapshots.take(store, config, client, now, say=say):
            send("buys", documents.clean(snapshots.document(store)) | {"as_of": now.astimezone(IST).isoformat()}, data_dir, say=say)
    except Exception as error:                     # a picture is never worth stopping prices for
        say(f"  buy pictures failed: {error}")
    try:                                            # two feeds a round, so prices are not held up
        headlines.index_alerts(store, prices, now, say=say)
        # no reading by Claude here: it can take minutes, and prices would stop meanwhile
        before = headlines.last_check()
        headlines.poll(store, data_dir, now, say=say, most=2, ask=None)
        if headlines.last_check() != before:
            send("watch", headlines.document(store, now) | {"as_of": now.astimezone(IST).isoformat()}, data_dir, say=say)
    except Exception as error:
        say(f"  news watcher failed: {error}")
    read = reading.apply(store, config, now, say=say)      # reports read while this was running
    if inbox.serve(store, config, data_dir, now, say=say):
        news_page(store, data_dir, now, say=say, request=request)
    chart_pages(store, config, data_dir, now, say=say, request=request, also=read)
    today_pages(store, client, config, data_dir, now, say=say, request=request)
    return True


def wait_for_sign_in(client, config: dict, say=print, clock=lambda: datetime.now(IST), sleep=timer.sleep,
                     notify=morning.remind) -> bool:
    """On a market day, wait (until the close) for the owner's own Kite sign-in. It never signs in itself."""
    closes = time.fromisoformat(config["paper"]["live"]["market_closes_at"])
    reminded = False
    while True:
        now = clock()
        if now.weekday() >= 5 or str(now.date()) in config["data"]["holidays"] or now.time() > closes:
            say("The market is closed.")
            return False
        if morning.signed_in(client):
            return True
        if not reminded:
            say(morning.REMINDER)
            notify()
            reminded = True
        sleep(60)


def sleeper(store: Store, client, config: dict, data_dir: Path, say=print, clock=lambda: datetime.now(IST), sleep=timer.sleep):
    """A replacement for sleep that keeps the live prices coming while it waits."""
    every = config["paper"]["live"]["every_seconds"]

    def nap(seconds: float) -> None:
        end = clock().timestamp() + seconds
        while True:
            tick(store, client, config, data_dir, clock(), say=say)
            left = end - clock().timestamp()
            if left <= 0:
                return
            sleep(min(every, left))

    return nap


def watch(store: Store, client, config: dict, data_dir: Path, say=print, clock=lambda: datetime.now(IST), sleep=timer.sleep) -> None:
    """Until the market closes."""
    nap = sleeper(store, client, config, data_dir, say, clock, sleep)
    closes = time.fromisoformat(config["paper"]["live"]["market_closes_at"])
    now = clock()
    if now.weekday() >= 5 or str(now.date()) in config["data"]["holidays"] or now.time() > closes:
        say("The market is closed.")
        return
    say("Live prices: on until the market closes. Fake money only.")
    while clock().time() <= closes:
        nap(config["paper"]["live"]["every_seconds"])
