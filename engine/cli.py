"""The `tr` command."""

import argparse
import sys

from engine import __version__, config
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


def main(argv: list[str] | None = None, client: KiteClient | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tr", description="Trading research. It never places orders.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check the rules files and the Kite session (read only)")
    parser.parse_args(argv)
    return doctor(client or KiteClient())  # the only command so far


if __name__ == "__main__":
    sys.exit(main())
