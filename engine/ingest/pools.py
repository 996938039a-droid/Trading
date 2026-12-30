"""The most traded stocks, ranked by median daily value traded (decision D10)."""

from datetime import date, timedelta

from .store import Store


def window_start(today: date, months: int) -> date:
    return today - timedelta(days=round(months * 30.44))


def rank(store: Store, symbols: list[str], rules: dict, today: date) -> dict[str, int]:
    """Fill the pools table. Returns how many stocks each pool holds."""
    since = window_start(today, rules["lookback_months"])
    wanted = set(symbols)
    ranked = [
        (symbol, value) for symbol, value in store.query(
            "select symbol, median(close * volume) v from candles_day where date >= ? "
            "group by symbol having count(*) >= ? order by v desc, symbol",
            since, rules["min_sessions_to_rank"])
        if symbol in wanted
    ]
    store.query("delete from pools")
    sizes = {}
    for pool, size in rules["pools"].items():
        sizes[pool] = store.put("pools", [
            {"pool": pool, "symbol": symbol, "rank": place, "median_value": value, "as_of": today}
            for place, (symbol, value) in enumerate(ranked[:size], 1)])
    return sizes
