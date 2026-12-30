"""The data health gate: broken or old data must never produce a signal."""

from datetime import datetime

from engine.ingest.candles import IST
from engine.ingest.history import SOURCE, table_of
from engine.ingest.store import Store, utc

BAD_ROW = "open <= 0 or low <= 0 or volume < 0 or high < greatest(open, close, low) or low > least(open, close, high)"


def check(store: Store, symbols: list[str], interval: str, benchmark: str, rules: dict, now: datetime,
          no_jump_check: tuple = ()) -> dict[str, tuple[str, str]]:
    """Return {symbol: (status, message)} and save it. status is ok, stale or broken."""
    table, day = table_of(interval), "date" if interval == "day" else "cast(ts + interval '330 minutes' as date)"
    latest = dict(store.query(f"select symbol, max({day}) from {table} group by symbol"))
    bad = dict(store.query(f"select symbol, count(*) from {table} where {BAD_ROW} group by symbol"))
    jumps = {}
    if interval == "day":
        jumps = dict(store.query(
            "select symbol, max(date) from (select symbol, date, close / lag(close) over "
            "(partition by symbol order by date) - 1 as move from candles_day) where abs(move) > ? group by symbol",
            rules["suspicious_jump_pct"] / 100))
    newest = latest.get(benchmark)
    old_benchmark = newest is None or (now.astimezone(IST).date() - newest).days > rules["benchmark_max_age_days"]
    results = {}
    for symbol in symbols:
        if symbol not in latest:
            result = ("broken", "no data")
        elif symbol in bad:
            result = ("broken", f"{bad[symbol]} impossible price rows")
        elif old_benchmark:
            result = ("stale", f"the benchmark's latest day is {newest or 'missing'}")
        elif latest[symbol] < newest:
            result = ("stale", f"latest {latest[symbol]}, market {newest}")
        elif symbol in jumps and symbol not in no_jump_check:
            result = ("ok", f"large one-day move on {jumps[symbol]}; check for a split")
        else:
            result = ("ok", "")
        results[symbol] = result
    store.put("data_health", [
        {"dataset": f"{table}:{symbol}", "as_of": utc(now), "status": status, "source": SOURCE, "message": message}
        for symbol, (status, message) in results.items()])
    return results
