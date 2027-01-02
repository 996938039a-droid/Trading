"""Each company's sector and finer industry, from Yahoo through yfinance (unofficial, personal use only)."""

from datetime import datetime

from .store import Store, utc


def lookup(symbol: str) -> str | None:
    import yfinance  # imported here so tests never touch the network

    return yfinance.Ticker(f"{symbol}.NS").info.get("sector")


def lookup_industry(symbol: str) -> str | None:
    import yfinance

    return yfinance.Ticker(f"{symbol}.NS").info.get("industry")


def update(store: Store, now: datetime, get=None, say=print, table: str = "sectors", column: str = "sector",
           every: bool = False) -> list[str]:
    """Look up pool stocks (or every company) with no sector or industry yet. Returns those still without one."""
    get = get or lookup
    wanted = [r[0] for r in store.query(f"select distinct symbol from {'companies' if every else 'pools'} where symbol not in "
                                        f"(select symbol from {table}) order by symbol")]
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
            store.put(table, [{"symbol": symbol, column: sector, "source": "yahoo via yfinance",
                                   "published_at": utc(now)}])
        else:
            unknown.append(symbol)
        if number % 100 == 0 or number == len(wanted):
            say(f"  {table}: {number} of {len(wanted)} done")
    return unknown
