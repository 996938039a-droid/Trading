"""Finds out how much history Kite really returns. Reports dates and counts, never prices."""

from datetime import date, timedelta

from engine.kite import KiteError, SessionExpired

from .candles import parse

SAMPLES = ("NSE:RELIANCE", "NSE:INFY", "NSE:NIFTY 50", "NSE:INDIA VIX")
BONUS_DAY = date(2024, 10, 28)  # Reliance 1:1 bonus: unadjusted prices would about halve here


def token_of(client, symbol: str) -> int:
    matches = client.resolve(symbol)["matches"]
    if not matches:
        raise KiteError(f"{symbol} is not in Kite's instrument list")
    return matches[0]["instrument_token"]


def bars(client, token, interval, start: date, days: int) -> list[dict]:
    end = start + timedelta(days=days - 1)
    return parse(client.candles(token, interval, f"{start} 00:00:00", f"{end} 23:59:59"))


def earliest(client, token, interval, first_year: int, days: int, today: date):
    """Date of the oldest bar, scanning forward one request at a time."""
    start = date(first_year, 1, 1)
    while start <= today:
        found = bars(client, token, interval, start, days)
        if found:
            return found[0]["ts"].date()
        start += timedelta(days=days)
    return None


def accepts(client, token, interval, days: int, today: date) -> bool:
    try:
        bars(client, token, interval, today - timedelta(days=days - 1), days)
        return True
    except SessionExpired:
        raise
    except KiteError:
        return False


def adjusted(client, token):
    closes = [b["close"] for b in bars(client, token, "day", BONUS_DAY - timedelta(days=15), 30)]
    if len(closes) < 2:
        return None
    return min(b / a for a, b in zip(closes, closes[1:])) > 0.7


def run(client, limits: dict, today: date, say=print) -> None:
    for symbol in SAMPLES:
        token = token_of(client, symbol)
        for interval, first_year in (("day", 1990), ("minute", 2010)):
            oldest = earliest(client, token, interval, first_year, limits[interval], today)
            say(f"{symbol} {interval}: oldest bar {oldest or 'none returned'}")
    token = token_of(client, SAMPLES[0])
    for interval, days in limits.items():
        say(f"{interval}: {days} days in one request {'works' if accepts(client, token, interval, days, today) else 'is refused'};"
            f" {days + 30} days {'also works' if accepts(client, token, interval, days + 30, today) else 'is refused'}")
    answer = adjusted(client, token)
    say("Split and bonus adjustment (Reliance, October 2024): "
        + {True: "old prices are adjusted", False: "old prices are NOT adjusted", None: "could not tell"}[answer])
