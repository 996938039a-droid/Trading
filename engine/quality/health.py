"""The data health gate: broken or old data must never produce a signal."""

from datetime import datetime, timedelta

from engine.ingest.candles import IST
from engine.ingest.history import SOURCE, table_of
from engine.ingest.store import Store, utc

def check(store: Store, symbols: list[str], interval: str, benchmark: str, rules: dict, now: datetime,
          no_jump_check: tuple = ()) -> dict[str, tuple[str, str]]:
    """Return {symbol: (status, message)} and save it. status is ok, stale or broken."""
    table, day = table_of(interval), "date" if interval == "day" else "cast(ts + interval '330 minutes' as date)"
    latest = dict(store.query(f"select symbol, max({day}) from {table} group by symbol"))
    store.set_aside(table, rules["price_tolerance_rs"])
    today = now.astimezone(IST).date()
    year_ago, recently = today - timedelta(days=365), today - timedelta(days=rules["broken_if_rejected_in_last_days"])
    rejected = {s: (every, year, recent) for s, every, year, recent in store.query(
        "select symbol, count(*), count(*) filter (where bar_at >= ?), count(*) filter (where bar_at >= ?) "
        "from rejected_bars where interval = ? group by symbol", year_ago, recently, interval)}
    last_year = dict(store.query(f"select symbol, count(*) from {table} where {day} >= ? group by symbol", year_ago))
    jumps = {}
    if interval == "day":
        jumps = dict(store.query(
            "select symbol, max(date) from (select symbol, date, close / lag(close) over "
            "(partition by symbol order by date) - 1 as move from candles_day) where abs(move) > ? and date >= ? "
            "group by symbol", rules["suspicious_jump_pct"] / 100,
            now.astimezone(IST).date() - timedelta(days=rules["warn_on_jumps_within_days"])))
    newest = latest.get(benchmark)
    old_benchmark = newest is None or (now.astimezone(IST).date() - newest).days > rules["benchmark_max_age_days"]
    results = {}
    for symbol in symbols:
        every, year, recent = rejected.get(symbol, (0, 0, 0))
        share = 100 * year / (year + last_year.get(symbol, 0)) if year else 0
        if symbol not in latest:
            result = ("broken", "no data")
        elif recent:
            result = ("broken", f"{recent} impossible price rows in the last few days")
        elif share > rules["broken_if_rejected_pct_of_last_year"]:
            result = ("broken", f"{share:.1f}% of the last year's rows were impossible")
        elif old_benchmark:
            result = ("stale", f"the benchmark's latest day is {newest or 'missing'}")
        elif latest[symbol] < newest:
            result = ("stale", f"latest {latest[symbol]}, market {newest}")
        else:
            notes = [f"{every} old impossible rows set aside"] if every else []
            if symbol in jumps and symbol not in no_jump_check:
                notes.append(f"large one-day move on {jumps[symbol]}; check for a split")
            result = ("ok", "; ".join(notes))
        results[symbol] = result
    store.put("data_health", [
        {"dataset": f"{table}:{symbol}", "as_of": utc(now), "status": status, "source": SOURCE, "message": message}
        for symbol, (status, message) in results.items()])
    return results
