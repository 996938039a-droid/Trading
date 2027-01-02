"""The `tr` command."""

import argparse
import csv
import json
import sys
import threading
import time
from datetime import date, datetime, time as time_of_day, timedelta
from pathlib import Path

import duckdb

from engine import __version__, live, config
from engine import chat_online
from engine.backtest import charges as charge_check, experiments, report as backtest_report
from engine.ingest import imports, instruments, probe, run, sectors, world
from engine.ingest.candles import IST, fetch as fetch_bars
from engine.ingest.store import Store, utc as store_time
from engine.news import inbox, reading, reports, watch as news_watch
from engine import control, jobs
from engine.alerts import telegram
from engine.intraday import runner as intraday
from engine.publish import cloud, server
from engine.strategies import daily as strategies
from engine.strategies import levels as chart_levels
from engine.strategies import model
from engine import learn
from engine.paper import broker, manual, morning
from engine.simulate import calibration, engine as simulator
from engine.kite import KiteClient, KiteError, RefusedCommand
from engine.screeners import report, screen

DATA_DIR = Path(__file__).resolve().parents[1] / "data"  # never committed
FIELDS = ("tradingsymbol", "name", "instrument_token")


def say(line: str) -> None:
    print(line, flush=True)


def doctor(client: KiteClient) -> int:
    loaded = config.load()
    print(f"Rules loaded, config version {loaded['version']}")
    try:
        status = client.doctor()
    except KiteError as error:
        print(f"Kite: {error}")
        return 1
    api = status.get("api") or {}
    if status.get("ok") and api.get("ok"):
        print(f"Kite session: working (Kite CLI {status.get('version')})")
        return 0
    print("Kite session: not working")
    for step in status.get("setup") or []:
        print(f"  to fix: {step}")
    if api.get("error"):
        print(f"  Kite said: {api['error']}")
    return 1


def run_universe(client: KiteClient) -> int:
    rules = config.load()["universe"]
    rows = instruments.all_nse(client)
    stocks = instruments.stocks(rows, rules["stocks_only"])
    DATA_DIR.mkdir(exist_ok=True)
    with open(DATA_DIR / "stocks.csv", "w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(stocks)
    missing = [s for s in rules["indices"] if s.split(":", 1)[1] not in rows]
    print(f"NSE rows from Kite: {len(rows)}. Company shares kept: {len(stocks)}. Saved to data/stocks.csv")
    print(f"Indices not found: {', '.join(missing) or 'none'}")
    return 0


def check_closes(store: Store, client, symbols: list[str], now: datetime) -> int:
    """Compare the last five stored closes with a fresh request to Kite."""
    settings, differences = config.load()["data"], 0
    end = now.astimezone(IST).date()
    for symbol in symbols:
        held = dict(store.query("select date, close from candles_day where symbol = ? order by date desc limit 5", symbol))
        if not held:
            print(f"{symbol}: nothing stored")
            differences += 1
            continue
        token = probe.token_of(client, f"NSE:{symbol}")
        fresh = {b["ts"].date(): b["close"] for b in fetch_bars(
            client, token, "day", min(held), end, settings["days_per_request"]["day"])}
        for day in sorted(held):
            same = fresh.get(day) == held[day]
            differences += not same
            print(f"{symbol} {day}: stored {held[day]}, Kite {fresh.get(day)}  {'same' if same else 'DIFFERENT'}")
    return 1 if differences else 0


def simulated(store: Store, loaded: dict, market, results: list, now: datetime) -> list[str]:
    mood = market.shared()["regime"]
    if not results or not mood:
        return []
    sim = simulator.Simulator(store, loaded, store_time(now))
    lines = [""]
    for r in results:
        qty = simulator.quantity(loaded, r.facts["close"], r.facts["atr"], mood)
        found = sim.run(r.symbol, mood, r.facts["close"], r.facts["atr"], qty)
        shown = simulator.text(found, qty)
        lines += [f"{r.symbol}: {shown[0]}"] + shown[1:]
    return lines


def alert_ideas(store: Store, now: datetime, say) -> None:
    """One notification after the morning run."""
    ideas = [r[0] for r in store.query("select symbol from scan_results where desk = 'swing' and status = 'signal' "
                                       "and date = ? order by total desc", now.date())]
    text = f"[Swing] Morning run done. {len(ideas)} swing ideas" + (f": {', '.join(ideas[:6])}" if ideas else "") + "."
    telegram.once(store, f"morning-{now.date()}", text, now, say=say, path="desks")


def take_from_app(store: Store, say) -> None:
    """Fake orders and report uploads made in the app, online or on this computer."""
    manual.from_file(store, DATA_DIR)
    cloud.pull_orders(store, say=say)
    cloud.pull_reports(say=say)
    reading.apply(store, config.load(), datetime.now(IST), say=say)


WATCH_SECONDS, LOOK_EVERY = 14 * 60, 20


def watch_opened(say, asked=None, build=None, seconds: int = WATCH_SECONDS, sleep=time.sleep, clock=time.monotonic,
                 talk=None) -> None:
    """Until the report reader runs again, build a page within seconds of it being opened in the app.

    Only the online list is read each time; the database is opened when there is something new on it.
    """
    asked, build = asked or cloud.chart_requests, build or build_opened
    built, until = set(), clock() + seconds
    every, news_at = news_watch.settings()["round_seconds"], None
    talk, answering = talk or answer_questions, None
    busy = lambda: answering is not None and answering.is_alive()
    # the next run cannot start before a long answer ends, so until then this one goes on reading the news
    while (at := clock()) < until or busy():
        # a model can take many minutes, so it answers beside this loop, not inside it
        if at < until and not busy():
            answering = threading.Thread(target=talk, args=(say,))
            answering.start()
        try:
            found = asked() - built
        except (cloud.CloudError, ValueError, KeyError):
            found = set()
        # building pages also reads the news feeds: at once, as each run lasts 14 minutes, then every ten
        news_due = news_at is None or at - news_at >= every
        if (found or news_due) and build(datetime.now(IST), say):
            built |= found
            news_at = at
        sleep(LOOK_EVERY)


def answer_questions(say) -> None:
    """Questions asked in the online app's chat, answered by the model on this computer."""
    try:
        chat_online.waiting(DATA_DIR, say=say)
    except Exception as error:                     # the pages must go on being built
        say(f"Chat not answered: {error}")


def build_opened(now: datetime, say) -> bool:
    """Build the stock pages opened in the app, when nothing else is using the database."""
    try:
        pages = Store(DATA_DIR / "market.duckdb")
    except duckdb.IOException:
        return False                               # live prices hold it and build the pages themselves
    try:
        live.build_asked(pages, config.load(), DATA_DIR, now, say=say)
    except Exception as error:                     # never fail the report reader over a page
        say(f"Opened pages not built: {error}")
    finally:
        pages.db.close()
    return True


def read_reports(store: Store | None, now: datetime, say) -> int:
    """Read newly uploaded reports. The database is opened only afterwards, and only if nobody else has it."""
    loaded = config.load()

    def show() -> None:
        live.send("report_reads", reading.document() | {"as_of": datetime.now(IST).isoformat()}, DATA_DIR, say=say)

    cloud.pull_reports(say=say)
    count = reading.read_new(now, changed=show, say=say)
    if all(s.get("applied") for s in reading.states().values() if s["status"] == "read"):
        say(f"Reports read: {count}")
        return 0
    opened = None
    try:
        if store is None:
            store = opened = Store.open_when_free(DATA_DIR / "market.duckdb", say=say, attempts=3, wait_seconds=10)
        if reading.apply(store, loaded, datetime.now(IST), say=say) and not live.market_open(loaded, datetime.now(IST)):
            jobs.publish(store, loaded, datetime.now(IST), DATA_DIR, say=say)
    except duckdb.IOException:
        say("The database is busy. The running program, or the next one, will load these figures.")
    finally:
        if opened:
            opened.db.close()
    say(f"Reports read: {count}")
    return 0


def alert_fills(store: Store, config: dict, now: datetime) -> None:
    """One phone alert for each fake buy and sale."""
    for desk, symbol, day, side, qty, price in store.query(
            "select desk, symbol, date, side, qty, price from paper_fills where date >= ? order by date",
            now.date() - timedelta(days=4)):
        telegram.once(store, f"fill-{desk}-{symbol}-{day}-{side}",
                      f"[{manual.label(store, config, desk, symbol)}] Fake {side} {qty} {symbol} at {price:,.2f} ({desk} desk, {day})", now, say=say)


def model_ranking(store, config: dict, now, say=print) -> list[str]:
    """The machine learning account's ranking for the month that has just ended, made now if not already kept."""
    days = [r[0] for r in store.query("select distinct date from candles_day where symbol = ? order by date",
                                      config["universe"]["indices"][0].split(":", 1)[1])]
    month_end = model.latest_month_end(days, now.astimezone(IST).date())
    return model.ranking(store, config, now, month_end, say) if month_end else []


def main(argv: list[str] | None = None, client: KiteClient | None = None, store: Store | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tr", description="Trading research. It never places orders.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check the rules files and the Kite session (read only)")
    commands.add_parser("probe", help="test how much price history Kite returns (read only)")
    commands.add_parser("universe", help="build the NSE stock list from Kite (read only)")
    fetch = commands.add_parser("fetch", help="download price history and world series")
    fetch.add_argument("stage", nargs="?", default="all", choices=["all", "rank", "daily", "minute", "global", "sectors", "allstocks"])
    commands.add_parser("health", help="check the stored data for gaps and bad rows")
    check = commands.add_parser("check", help="compare stored closing prices with Kite")
    check.add_argument("symbols", nargs="+", metavar="SYMBOL")
    load = commands.add_parser("import", help="load a CSV file of data you collected")
    load.add_argument("kind", choices=sorted(imports.KINDS))
    load.add_argument("file", type=Path)
    scan = commands.add_parser("scan", help="run a screen on the stored data")
    scan.add_argument("desk", choices=["swing", "long"])
    explain = commands.add_parser("explain", help="show why one stock passed or failed")
    explain.add_argument("symbol")
    explain.add_argument("desk", nargs="?", default="swing", choices=["swing", "long"])
    collect = commands.add_parser("collect", help="web search collection: what to look for, and loading what was found")
    collect.add_argument("step", choices=["plan", "load"])
    commands.add_parser("backtest", help="test the swing rules on past data")
    commands.add_parser("paper", help="settle the fake accounts and write today's fake orders")
    commands.add_parser("daily", help="fetch new prices, check them, then run the fake accounts")
    commands.add_parser("morning", help="wait for your Kite sign-in, then fetch, check and scan")
    commands.add_parser("calibrate", help="test how honest the simulator's chances were on past signals")
    commands.add_parser("test-alert", help="send a test notification to your phone")
    commands.add_parser("reports", help="list the annual report PDFs to download, or read the uploaded ones").add_argument(
        "step", nargs="?", choices=["read"])
    commands.add_parser("publish", help="rebuild the dashboard data and send it online if set up")
    commands.add_parser("weekly", help="backup, calibration and report (and the monthly long-term scan)")
    commands.add_parser("backup", help="save everything that cannot be downloaded again")
    commands.add_parser("intraday", help="watch today's market with fake money (needs your Kite sign-in)")
    replay = commands.add_parser("replay", help="run the intraday desk on recorded days")
    replay.add_argument("first", type=date.fromisoformat, metavar="DATE")
    replay.add_argument("last", type=date.fromisoformat, nargs="?", metavar="END_DATE")
    commands.add_parser("model-ranking", help="rank stocks for the machine learning account (about 40 minutes)")
    commands.add_parser("close", help="save the last closing prices, provisional (needs your Kite sign-in)")
    commands.add_parser("web", help="open the dashboard on this computer")
    commands.add_parser("pause", help="kill switch: no new fake orders")
    commands.add_parser("resume", help="turn new signals back on")
    commands.add_parser("telegram-id", help="find your Telegram chat id for .env")
    commands.add_parser("experiment", help="try rule changes on early years, judge the best on later years")
    commands.add_parser("live", help="live prices and your fake orders until the market closes (needs your Kite sign-in)")
    commands.add_parser("strategies", help="test every chart-pattern strategy on past prices (slow)")
    commands.add_parser("levels", help="test chart-based entry, stop and target on past prices (slow)")
    commands.add_parser("check-charges", help="compare our charges with Kite's calculator (read only)")
    args = parser.parse_args(argv)
    client = client or KiteClient()
    now = datetime.now(IST)
    opened, alerting = None, False
    try:
        if args.command in ("pause", "resume"):
            control.set_paused(args.command == "pause")
            say(f"New signals are {'paused' if args.command == 'pause' else 'on'}.")
            return 0
        if args.command == "web":
            return server.serve(DATA_DIR, say=say)
        if args.command == "telegram-id":
            return telegram.chat_ids(say=say)
        if args.command == "doctor":
            return doctor(client)
        if args.command == "probe":
            probe.run(client, config.load()["data"]["days_per_request"], now.date(), say=say)
            return 0
        if args.command == "check-charges":
            lines, same = charge_check.compare(client, config.load()["costs"])
            print("\n".join(lines))
            return 0 if same else 1
        if args.command == "universe":
            return run_universe(client)
        if args.command == "morning":
            # wait before opening the database, so other commands can use it meanwhile
            rules = config.load()
            if now.weekday() >= 5 or str(now.date()) in rules["data"]["holidays"]:
                say("The market is closed today. Nothing to do.")
                return 0
            if not morning.wait(client, rules, say=say):
                say("No Kite sign-in in time. Prices were not updated, so no new orders today.")
                telegram.send("No Kite sign-in by the deadline: no new prices or fake orders today.", say=say)
                return 1
            args.command, now, alerting = "daily", datetime.now(IST), True
        if args.command == "reports" and args.step == "read":
            code = read_reports(store, now, say)
            build_opened(now, say)                 # this task runs every 15 minutes
            if cloud.settings():
                watch_opened(say)
            return code
        if args.command == "collect" and store is None:
            try:
                store = opened = Store(DATA_DIR / "market.duckdb")
            except duckdb.IOException:
                if inbox.hand_over(args.step, DATA_DIR):   # live prices hold the database: they do it for us
                    return 0
        if store is None:
            store = opened = Store.open_when_free(DATA_DIR / "market.duckdb", say=say)
        loaded = config.load()
        if args.command == "import":
            print(f"Loaded {imports.load(store, args.kind, args.file, now)} rows")
            return 0
        if args.command == "health":
            return run.report_health(store, loaded, now, say=say)
        if args.command == "check":
            return check_closes(store, client, [s.upper() for s in args.symbols], now)
        if args.command in ("scan", "explain"):
            desk = "long_term" if args.desk == "long" else "swing"
            if args.command == "scan":
                market, results = screen.scan(store, loaded, desk, now)
                lines = report.scan(market, results, desk)
                if desk == "swing":
                    lines += simulated(store, loaded, market, [r for r in results if r.status == "signal"], now)
            else:
                symbol = args.symbol.upper()
                market, checked = screen.prepare(store, loaded, desk, now, extra=[symbol])
                result = screen.evaluate(market, symbol, desk, checked[symbol])
                lines = report.explain(market, result)
                if desk == "swing" and result.status in ("signal", "watch"):
                    lines += simulated(store, loaded, market, [result], now)
                if symbol not in market.pool:
                    lines.insert(1, "  note: not among the most traded stocks, so the screen skips it")
            print("\n".join(lines))
            return 0
        if args.command == "backtest":
            text = "\n".join(backtest_report.run(store, loaded, now, say=say))
            DATA_DIR.mkdir(exist_ok=True)
            (DATA_DIR / f"backtest-{now:%Y%m%d-%H%M}.txt").write_text(text, encoding="utf-8")
            print("\n" + text)
            return 0
        if args.command == "paper":
            print("\n".join(broker.run(store, loaded, now, say=say)))
            strategies.run(store, loaded, now, say=say)
            return 0
        if args.command == "daily":
            failed = world.update(store, loaded["data"], now, say=say)
            failed += run.fetch(store, client, loaded, now, "daily", say=say)
            failed += run.fetch(store, client, loaded, now, "minute", say=say)
            run.report_health(store, loaded, now, say=say)
            telegram.commands(say=say)
            cloud.pull_pause(say=say)
            take_from_app(store, say)
            print("\n".join(broker.run(store, loaded, now, say=say)))
            strategies.run(store, loaded, now, say=say)
            manual.settle(store, loaded, now, say=say)
            try:
                learn.update(store, loaded, now, say=say)
            except Exception as error:                 # the log must never stop the morning run
                say(f"  trade log failed: {error}")
            problems = broker.reconcile(store, loaded)
            for line in problems:
                say(f"LEDGER: {line}")
            alert_fills(store, loaded, now)
            alert_ideas(store, now, say)
            jobs.publish(store, loaded, now, DATA_DIR, say=say)
            if problems or failed:
                telegram.send("Morning run needs a look. " + " ".join(problems) +
                              (f" Failed downloads: {', '.join(failed[:10])}" if failed else ""), say=say)
            say(f"Failed downloads: {', '.join(failed) or 'none'}")
            # last, so that orders and the app never wait for it; skipped if the market-hours run needs the database soon
            if not time_of_day(8, 20) <= datetime.now(IST).time() <= time_of_day(15, 30):
                live.update_the_rest(store, client, loaded, datetime.now(IST), say=say)
            return 0
        if args.command == "test-alert":
            sent = telegram.send("Test notification. Alerts are working.", say=say)
            say("Sent." if sent else "No phone is registered yet (open the app, Settings, Turn on notifications).")
            return 0 if sent else 1
        if args.command == "reports":
            reports.FOLDER.mkdir(parents=True, exist_ok=True)
            cloud.pull_reports(say=say)
            reports.extract(say=say)
            print("\n".join(reports.lines(reports.needed(store, now.date()))))
            return 0
        if args.command == "publish":
            take_from_app(store, say)
            jobs.publish(store, loaded, now, DATA_DIR, say=say)
            return 0
        if args.command == "weekly":
            alerting = True
            jobs.weekly(store, loaded, now, DATA_DIR, say=say)
            model_ranking(store, loaded, now, say)          # in case the month.s first morning run could not make it
            learn.update(store, loaded, now, say=say)
            learn.test_ideas(store, loaded, now, DATA_DIR, say=say)
            return 0
        if args.command == "model-ranking":
            order = model_ranking(store, loaded, now, say)
            say("Top 15: " + ", ".join(order[:15]) if order else "No ranking could be made.")
            return 0 if order else 1
        if args.command == "close":
            if live.market_open(loaded, now):
                say("The market is open: live prices cover it.")
                return 0
            live.close_prices(store, client, loaded, DATA_DIR, now, say=say)
            return 0
        if args.command == "backup":
            jobs.backup(store, DATA_DIR, now, say=say)
            return 0
        if args.command == "replay":
            first = args.first
            text = "\n".join(intraday.replay(store, loaded, first, args.last or first, now, say=say))
            DATA_DIR.mkdir(exist_ok=True)
            (DATA_DIR / f"intraday-{now:%Y%m%d-%H%M}.txt").write_text(text, encoding="utf-8")
            print(text)
            return 0
        if args.command == "intraday":
            alerting = True
            if not live.wait_for_sign_in(client, loaded, say=say):
                return 0
            try:
                intraday.live(store, client, loaded, say=say, sleep=live.sleeper(store, client, loaded, DATA_DIR, say=say),
                              show=lambda found: live.send("intraday", found, DATA_DIR, say=say))
            except ValueError as error:
                say(f"Intraday desk not run: {error}")
            live.watch(store, client, loaded, DATA_DIR, say=say)
            live.after_close(store, client, loaded, DATA_DIR, say=say)
            return 0
        if args.command == "strategies":
            results = strategies.test(store, loaded, now, say=say)
            lines = [f"Chart-pattern strategies, tested {now:%d %b %Y}. Rules and pass mark: docs/STRATEGIES.md."]
            lines += [f"{loaded['strategies']['daily'][k]['name']}: {strategies.describe(r)}" for k, r in results.items()]
            days = [r[0] for r in store.query("select distinct cast(ts as date) from candles_minute order by 1")]
            if days:
                names = {"orb": "Opening range breakout"} | {k: v["name"] for k, v in loaded["strategies"]["intraday"].items()}
                for kind, title in names.items():
                    say(f"Replaying {title}")
                    got = intraday.replay(store, loaded, days[0], days[-1], now, say=say, kind=kind)
                    lines += [f"{title} (too little history to pass or fail): {got[0]} {got[1]}"]
                    results[kind] = {"passes": None, "note": got[1], "days": len(days)}
            strategies.save_test(results, DATA_DIR, now)
            (DATA_DIR / f"strategies-{now:%Y%m%d-%H%M}.txt").write_text("\n".join(lines), encoding="utf-8")
            print("\n" + "\n".join(lines))
            return 0
        if args.command == "live":
            alerting = True
            if not live.wait_for_sign_in(client, loaded, say=say):
                return 0
            live.watch(store, client, loaded, DATA_DIR, say=say)
            live.after_close(store, client, loaded, DATA_DIR, say=say)
            return 0
        if args.command == "levels":
            text = "\n".join(chart_levels.describe(chart_levels.test(store, loaded, now, say=say)))
            first, last = store.query("select cast(min(ts) as date), cast(max(ts) as date) from candles_minute")[0]
            text = "Intraday\n" + "\n".join(
                f"{title}: {intraday.replay(store, loaded, first, last, now, say=say, kind=kind)[1]}"
                for kind, title in (("levels", "Chart levels"), ("orb", "Current"))) + "\n\nSwing\n" + text if first else text
            DATA_DIR.mkdir(exist_ok=True)
            (DATA_DIR / "levels_test.txt").write_text(text, encoding="utf-8")
            print("\n" + text)
            return 0
        if args.command == "calibrate":
            text = "\n".join(calibration.run(store, loaded, now, say=say))
            DATA_DIR.mkdir(exist_ok=True)
            (DATA_DIR / f"calibration-{now:%Y%m%d-%H%M}.txt").write_text(text, encoding="utf-8")
            print("\n" + text)
            return 0
        if args.command == "experiment":
            text = "\n".join(experiments.run(store, loaded, now, say=say))
            DATA_DIR.mkdir(exist_ok=True)
            (DATA_DIR / f"experiment-{now:%Y%m%d-%H%M}.txt").write_text(text, encoding="utf-8")
            print("\n" + text)
            return 0
        if args.command == "collect":
            inbox.run(store, loaded, args.step, now, DATA_DIR)
            return 0
        if args.stage == "sectors":
            live.label_the_rest(store, now, say=say)
            unknown = sectors.update(store, now, say=say)
            say(f"Finished. No sector found for {len(unknown)}: {', '.join(unknown[:30]) or 'none'}")
            unknown = sectors.update(store, now, get=sectors.lookup_industry, say=say, table="industries", column="industry")
            say(f"Finished. No industry found for {len(unknown)}: {', '.join(unknown[:30]) or 'none'}")
            return 0
        failed = []
        if args.stage in ("all", "global"):
            say("World series from Yahoo")
            failed += world.update(store, loaded["data"], now, say=say)
        if args.stage != "global":
            failed += run.fetch(store, client, loaded, now, args.stage, say=say)
        say(f"Finished. Failed: {', '.join(failed) if failed else 'none'}")
        return 1 if failed else 0
    except (KiteError, RefusedCommand, ValueError, OSError, imports.BadFile) as error:
        print(f"Stopped: {error}")
        if alerting:
            telegram.send(f"Trading {args.command} run failed: {type(error).__name__}. See data/logs on the computer.", say=say)
        return 1
    except Exception as error:
        if alerting:
            telegram.send(f"Trading {args.command} run crashed: {type(error).__name__}. See data/logs on the computer.", say=say)
        raise
    finally:
        if opened:
            opened.close()


if __name__ == "__main__":
    sys.exit(main())
