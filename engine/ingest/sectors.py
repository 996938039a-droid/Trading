"""Each company's sector, from Yahoo through yfinance (unofficial, personal use only)."""

from datetime import datetime

from .store import Store, utc


def lookup(symbol: str) -> str | None:
    import yfinance  # imported here so tests never touch the network

    return yfinance.Ticker(f"{symbol}.NS").info.get("sector")


def update(store: Store, now: datetime, get=lookup, say=print) -> list[str]:
    """Look up pool stocks that have no sector yet. Returns those still without one."""
    wanted = [r[0] for r in store.query("select distinct symbol from pools where symbol not in "
                                        "(select symbol from sectors) order by symbol")]
    unknown, errors = [], 0
    for number, symbol in enumerate(wanted, 1):
        try:
            sector = get(symbol)
            errors = 0
        except Exception as error:  # yfinance raises many kinds of errors
            sector, errors = None, errors + 1
            if errors >= 10:
                say(f"  stopped after repeated errors: {type(error).__name__}: {error}")
                unknown += wanted[number - 1:]
                break
        if sector:
            store.put("sectors", [{"symbol": symbol, "sector": sector, "source": "yahoo via yfinance",
                                   "published_at": utc(now)}])
        else:
            unknown.append(symbol)
        if number % 100 == 0 or number == len(wanted):
            say(f"  sectors: {number} of {len(wanted)} done")
    return unknown
