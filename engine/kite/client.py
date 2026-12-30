"""Runs allowed Kite CLI commands with rate limits, retries and clear errors.

This module never signs in, never reads Kite's saved session and never sends an order.
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .allowlist import RefusedCommand, validate

# Requests a second that Kite allows, from its troubleshooting guide (see docs/RESEARCH.md).
RATES = {"historical": 3, "quote": 1, "other": 10}
ATTEMPTS = 3
SIGN_IN = "Kite session missing or expired. In your own terminal run: kite auth login"


class KiteError(Exception):
    """Kite CLI ran but the request failed."""


class SessionExpired(KiteError):
    """The owner needs to sign in again."""


class KiteNotInstalled(KiteError):
    """The kite program was not found."""


def find_kite() -> str:
    found = shutil.which("kite")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")  # default folder of the Windows installer
    if local and (path := Path(local) / "Programs" / "kite" / "kite.exe").is_file():
        return str(path)
    raise KiteNotInstalled("Kite CLI was not found. Install it, then open a new terminal.")


def _is_temporary(kind: str, message: str) -> bool:
    text = message.lower()
    if kind == "CloudflareBlocked":
        return False  # Kite's guidance: wait, do not loop
    return kind == "NetworkException" or any(
        s in text for s in ("too many requests", "request failed", "timed out", "429", "502", "503", "504")
    )


class KiteClient:
    def __init__(self, executable=None, runner=subprocess.run, clock=time.monotonic, sleep=time.sleep):
        self._executable = executable
        self._runner, self._clock, self._sleep = runner, clock, sleep
        self._last: dict[str, float] = {}

    def _wait(self, rate: str) -> None:
        if rate in self._last:
            wait = self._last[rate] + 1 / RATES[rate] - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last[rate] = self._clock()

    def run(self, args: list[str], timeout: float = 60):
        """Run one read-only command and return its JSON. Refuses everything else."""
        command, spec = validate(args)  # before anything is started
        executable = self._executable or find_kite()
        for attempt in range(1, ATTEMPTS + 1):
            self._wait(spec.rate)
            try:
                done = self._runner(
                    [executable, "--json", *args],
                    capture_output=True, text=True, encoding="utf-8", timeout=timeout, stdin=subprocess.DEVNULL,
                )
            except subprocess.TimeoutExpired:
                kind, message = "Timeout", "timed out"
            except FileNotFoundError:
                raise KiteNotInstalled("Kite CLI was not found.") from None
            else:
                try:
                    data = json.loads(done.stdout)
                except ValueError:
                    data, kind, message = None, "BadOutput", (done.stderr or "no readable output").strip()[:300]
                else:
                    error = data.get("error") if isinstance(data, dict) and data.get("ok") is False else None
                    if error is None and (done.returncode == 0 or command == ("doctor",)):
                        return data
                    error = error if isinstance(error, dict) else {}
                    kind, message = error.get("type", "Error"), error.get("message", "unknown error")
                    if kind in ("MissingSession", "TokenException") or "session expired" in message.lower():
                        raise SessionExpired(f"{SIGN_IN} ({message})")
            if attempt == ATTEMPTS or not (kind == "Timeout" or _is_temporary(kind, message)):
                raise KiteError(f"{kind}: {message}")
            self._sleep(2 ** (attempt - 1))

    # Named read-only calls
    def doctor(self) -> dict:
        """Setup and session status. Only fields that hold no identifiers or keys are returned."""
        full = self.run(["doctor"])
        return {key: full.get(key) for key in ("ok", "version", "setup", "api")}

    def holdings(self):
        return self.run(["portfolio", "holdings"])

    def positions(self):
        return self.run(["portfolio", "positions"])

    def portfolio_summary(self):
        return self.run(["portfolio", "summary"])

    def margins(self, segment: str = "equity"):
        return self.run(["user", "margins", "--segment", segment])

    def ltp(self, instruments: list[str]):
        return self.run(["market", "ltp", *instruments])

    def ohlc(self, instruments: list[str]):
        return self.run(["market", "ohlc", *instruments])

    def quote(self, instruments: list[str]):
        return self.run(["market", "quote", *instruments])

    def search(self, text: str, limit: int = 20):
        return self.run(["market", "search", text, "--limit", str(limit)])

    def resolve(self, symbol: str):
        return self.run(["market", "resolve", symbol])

    def candles(self, token: int, interval: str, start: str, end: str, oi: bool = False):
        args = ["historical", "candles", "--instrument-token", str(token), "--interval", interval,
                "--from", start, "--to", end]
        return self.run(args + (["--oi"] if oi else []))

    def ticks(self, instruments: list[str], limit: int = 10, timeout_seconds: int = 30, mode: str = "quote"):
        args = ["stream", "ticks", *instruments, "--mode", mode, "--limit", str(limit),
                "--timeout-seconds", str(timeout_seconds)]
        return self.run(args, timeout=timeout_seconds + 30)

    def charges(self, orders: list[dict]):
        """Cost calculator only: Kite works out the charges and places nothing."""
        return self.run(["margins", "charges", "--input-json", json.dumps(orders)])


__all__ = ["KiteClient", "KiteError", "KiteNotInstalled", "RefusedCommand", "SessionExpired", "find_kite"]
