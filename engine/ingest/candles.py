"""Reads price bars from Kite's answer and asks for long histories in pieces."""

from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def parse(reply) -> list[dict]:
    """Kite gives each bar as [time, open, high, low, close, volume, (open interest)]."""
    body = reply.get("data", reply) if isinstance(reply, dict) else reply
    rows = body.get("candles") if isinstance(body, dict) else body
    if not isinstance(rows, list):
        shape = sorted(reply) if isinstance(reply, dict) else type(reply).__name__
        raise ValueError(f"unexpected candle answer from Kite: {shape}")
    bars = []
    for row in rows:
        bars.append({
            "ts": datetime.fromisoformat(row[0]).astimezone(IST),
            "open": float(row[1]), "high": float(row[2]), "low": float(row[3]), "close": float(row[4]),
            "volume": int(row[5]),
            "open_interest": int(row[6]) if len(row) > 6 else None,
        })
    return bars


def windows(start: date, end: date, days: int):
    """Split start..end (both included) into pieces of at most `days` days."""
    while start <= end:
        last = min(start + timedelta(days=days - 1), end)
        yield start, last
        start = last + timedelta(days=1)


def fetch(client, token: int, interval: str, start: date, end: date, days: int) -> list[dict]:
    bars = []
    for first, last in windows(start, end, days):
        bars += parse(client.candles(token, interval, f"{first} 00:00:00", f"{last} 23:59:59"))
    return bars


def known_at(bar_time: datetime, interval: str, day_known_at: str) -> datetime:
    """The earliest moment this bar could have been used (prevents look-ahead).

    A daily close is only final some time after the market shuts, so it counts from the next day.
    """
    if interval == "day":
        return datetime.combine(bar_time.date() + timedelta(days=1), time.fromisoformat(day_known_at), IST)
    return bar_time + timedelta(minutes=1)
