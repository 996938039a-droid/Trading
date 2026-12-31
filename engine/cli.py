"""The `tr` command."""

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from engine import __version__, config
from engine.backtest import charges as charge_check, experiments, report as backtest_report
from engine.ingest import imports, instruments, probe, run, sectors, world
from engine.ingest.candles import IST, fetch as fetch_bars
from engine.ingest.store import Store, utc as store_time
from engine.news import findings, worklist
from engine.paper import broker, morning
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


def run_collect(store: Store, loaded: dict, step: str, now: datetime) -> int:
    inbox = DATA_DIR / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    if step == "plan":
        plan = worklist.build(store, loaded, now)
        plan["names"] = {s: plan["names"].get(s) for s in plan["companies"]}
        (inbox / "worklist.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
        print(f"Wrote data/inbox/worklist.json: {len(plan['companies'])} companies still to check")
        return 0
    found = inbox / "findings.jsonl"
    symbols = {r[0] for r in store.query("select symbol from companies union select symbol from pools")}
    stored, refused = findings.load(store, loaded, found.read_text(encoding="utf-8-sig").splitlines(), symbols, now)
    for line in refused:
        print(f"  refused {line}")
    print(f"Stored: {stored or 'nothing'}. Refused: {len(refused)}")
    found.replace(inbox / f"findings-{now:%Y%m%d-%H%M%S}.done.jsonl")
    plan = worklist.build(store, loaded, now)
    left = plan["checks_due"]
    if plan["need_company_figures"]:
        print(f"Company figures still missing: {', '.join(plan['need_company_figures'])} (try each once, or say why not)")
    print(f"Still to check: {len(left)} companies" + (f": {', '.join(left)}" if left else ". The list is finished."))
    return 0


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
    commands.add_parser("experiment", help="try rule changes on early years, judge the best on later years")
    commands.add_parser("check-charges", help="compare our charges with Kite's calculator (read only)")
    args = parser.parse_args(argv)
    client = client or KiteClient()
    now = datetime.now(IST)
    opened = None
    try:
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
                return 1
            args.command, now = "daily", datetime.now(IST)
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
            return 0
        if args.command == "daily":
            failed = world.update(store, loaded["data"], now, say=say)
            failed += run.fetch(store, client, loaded, now, "daily", say=say)
            run.report_health(store, loaded, now, say=say)
            print("\n".join(broker.run(store, loaded, now, say=say)))
            say(f"Failed downloads: {', '.join(failed) or 'none'}")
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
            return run_collect(store, loaded, args.step, now)
        if args.stage == "sectors":
            unknown = sectors.update(store, now, say=say)
            say(f"Finished. No sector found for {len(unknown)}: {', '.join(unknown[:30]) or 'none'}")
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
        return 1
    finally:
        if opened:
            opened.close()


if __name__ == "__main__":
    sys.exit(main())
