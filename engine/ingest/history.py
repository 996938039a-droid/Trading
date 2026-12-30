"""Downloads price history from Kite, resuming where it stopped."""

from datetime import date, datetime, timedelta

from engine.kite import KiteError, SessionExpired

from .candles import IST, fetch, known_at
from .store import Store, utc

SOURCE = "kite"
MAX_FAILURES_IN_A_ROW = 5


def table_of(interval: str) -> str:
    return "candles_day" if interval == "day" else "candles_minute"


def _rows(symbol, interval, bars, settings, now) -> list[dict]:
    rows = {}
    for bar in bars:
        known = known_at(bar["ts"], interval, settings["day_bar_known_next_day_at"])
        if known > now:
            continue  # the bar is still forming
        row = {k: bar[k] for k in ("open", "high", "low", "close", "volume")}
        row |= {"symbol": symbol, "source": SOURCE, "published_at": utc(known)}
        if interval == "day":
            row |= {"date": bar["ts"].date(), "open_interest": bar["open_interest"], "adjusted": True}
        else:
            row["ts"] = utc(bar["ts"])
        rows[row["date"] if interval == "day" else row["ts"]] = row
    return list(rows.values())


def _prices_changed(store: Store, interval, symbol, rows) -> bool:
    """Has Kite rewritten prices we already hold? That happens after a split or bonus."""
    key = "date" if interval == "day" else "ts"
    held = dict(store.query(f"select {key}, close from {table_of(interval)} where symbol = ? and {key} >= ?",
                            symbol, min(r[key] for r in rows)))
    if held:  # the newest close may have been stored before it was final; a split shows on older days too
        del held[max(held)]
    return any(r[key] in held and abs(r["close"] / held[r[key]] - 1) > 0.005 for r in rows if held.get(r[key]))


def update(store: Store, client, symbol: str, token: int, interval: str, start: date,
           settings: dict, now: datetime) -> int:
    """Bring one symbol up to date from `start`. Returns the number of bars written."""
    table, days = table_of(interval), settings["days_per_request"][interval]
    key = "date" if interval == "day" else "ts"
    today = now.astimezone(IST).date()
    covered = store.query("select from_date from coverage where symbol = ? and interval = ?", symbol, interval)
    covered = covered[0][0] if covered else None
    newest = store.query(f"select max({key}) from {table} where symbol = ?", symbol)[0][0]
    begin = start
    if newest and covered and covered <= start:
        newest = newest if interval == "day" else newest.date()
        begin = max(start, newest - timedelta(days=settings["overlap_days"]))
    rows = _rows(symbol, interval, fetch(client, token, interval, begin, today, days), settings, now)
    if rows and begin != start and _prices_changed(store, interval, symbol, rows):
        begin = min(start, covered)
        rows = _rows(symbol, interval, fetch(client, token, interval, begin, today, days), settings, now)
        store.query(f"delete from {table} where symbol = ?", symbol)
    written = store.put(table, rows)
    store.put("coverage", [{"symbol": symbol, "interval": interval,
                            "from_date": min(begin, covered) if covered else begin}])
    return written


def update_many(store, client, stocks: list[tuple[str, int]], interval, start, settings, now, say=print) -> list[str]:
    """Update many symbols. One bad symbol is reported; a lost session stops the run."""
    failed, in_a_row = [], 0
    for number, (symbol, token) in enumerate(stocks, 1):
        try:
            update(store, client, symbol, token, interval, start, settings, now)
            in_a_row = 0
        except SessionExpired:
            raise
        except (KiteError, ValueError) as error:
            failed.append(symbol)
            in_a_row += 1
            say(f"  {symbol}: {error}")
            if "Cloudflare" in str(error) or in_a_row >= MAX_FAILURES_IN_A_ROW:
                raise KiteError("too many failures; wait a while, then run the same command again") from error
        if number % 100 == 0 or number == len(stocks):
            say(f"  {interval}: {number} of {len(stocks)} done")
    return failed
