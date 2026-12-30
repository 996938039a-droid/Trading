"""The `tr` command."""

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

from engine import __version__, config
from engine.ingest import instruments, probe
from engine.ingest.candles import IST
from engine.kite import KiteClient, KiteError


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


def run_probe(client: KiteClient) -> int:
    limits = config.load()["data"]["days_per_request"]
    probe.run(client, limits, datetime.now(IST).date(), say=lambda line: print(line, flush=True))
    return 0


DATA_DIR = Path(__file__).resolve().parents[1] / "data"  # never committed
FIELDS = ("tradingsymbol", "name", "instrument_token")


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


def main(argv: list[str] | None = None, client: KiteClient | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tr", description="Trading research. It never places orders.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check the rules files and the Kite session (read only)")
    commands.add_parser("probe", help="test how much price history Kite returns (read only)")
    commands.add_parser("universe", help="build the NSE stock list from Kite (read only)")
    args = parser.parse_args(argv)
    client = client or KiteClient()
    if args.command == "doctor":
        return doctor(client)
    try:
        return {"probe": run_probe, "universe": run_universe}[args.command](client)
    except (KiteError, ValueError) as error:
        print(f"Stopped: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
