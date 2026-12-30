"""World indices, rates, currency and oil from Yahoo through yfinance.

Unofficial and for personal use only. A series that fails is reported and left empty.
"""

from datetime import date, datetime, time, timedelta

from .candles import IST
from .store import Store, utc


def download(ticker: str, start: date) -> list[tuple[date, float]]:
    import yfinance  # imported here so tests never touch the network

    frame = yfinance.Ticker(ticker).history(start=str(start), interval="1d", auto_adjust=False)
    return [(stamp.date(), float(close)) for stamp, close in frame["Close"].items() if close == close]


def update(store: Store, settings: dict, now: datetime, get=download, say=print) -> list[str]:
    failed = []
    at = time.fromisoformat(settings["global_known_at"])
    for series, ticker in settings["global_series"].items():
        try:
            values = get(ticker, date.fromisoformat(settings["global_history_from"]))
        except Exception as error:  # yfinance raises many kinds of errors
            values = []
            say(f"  {series}: {type(error).__name__}: {error}")
        rows = []
        for day, value in values:
            known = datetime.combine(day + timedelta(days=1), at, IST)
            if known <= now:
                rows.append({"series": series, "date": day, "value": value,
                             "source": "yahoo via yfinance", "published_at": utc(known)})
        store.put("global_series", rows)
        if rows:
            say(f"  {series}: {len(rows)} days, {rows[0]['date']} to {rows[-1]['date']}")
        else:
            failed.append(series)
    return failed
