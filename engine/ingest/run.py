"""The data commands behind `tr fetch`, `tr health` and `tr check`."""

from datetime import date, datetime

from engine.quality import health

from . import history, instruments, pools
from .candles import IST
from .store import Store


def index_tokens(rows: dict, symbols: list[str]) -> list[tuple[str, int]]:
    return [(s.split(":", 1)[1], rows[s.split(":", 1)[1]]["instrument_token"]) for s in symbols]


def fetch(store: Store, client, config: dict, now: datetime, stage: str = "all", say=print) -> list[str]:
    universe, data = config["universe"], config["data"]
    today = now.astimezone(IST).date()
    rows = instruments.all_nse(client)
    stocks = instruments.stocks(rows, universe["stocks_only"])
    tokens = {r["tradingsymbol"]: r["instrument_token"] for r in stocks}
    indices = index_tokens(rows, universe["indices"])
    store.put("companies", [{"symbol": r["tradingsymbol"], "name": r["name"]} for r in stocks])
    failed = []

    def get(chosen, interval, start):
        failed.extend(history.update_many(store, client, chosen, interval, start, data, now, say))

    def members(pool):
        names = [r[0] for r in store.query("select symbol from pools where pool = ? order by rank", pool)]
        if not names:
            raise ValueError("no stock pools yet; run: tr fetch rank")
        return [(s, tokens[s]) for s in names if s in tokens]

    day_start = date.fromisoformat(data["history_from"]["day"])
    if stage in ("rank", "all"):
        say(f"Ranking {len(stocks)} stocks by value traded")
        since = pools.window_start(today, universe["lookback_months"])
        get(list(tokens.items()), "day", since)
        say(f"Pools: {pools.rank(store, list(tokens), universe, today)}")
    if stage == "rank":  # stocks new to a pool need their full history straight away
        for interval, pool in (("day", "swing"), ("minute", "intraday")):
            start = date.fromisoformat(data["history_from"][interval])
            done = {r[0] for r in store.query("select symbol from coverage where interval = ? and from_date <= ?", interval, start)}
            if done and (new := [m for m in members(pool) if m[0] not in done]):
                say(f"New in the {pool} pool: {', '.join(s for s, _ in new)}")
                get(new, interval, start)
    if stage == "allstocks":  # for backtests: a fair stock pool for past dates needs every stock's history
        say(f"Full daily history for all {len(tokens)} stocks")
        get(list(tokens.items()), "day", day_start)
    if stage in ("daily", "all"):
        say("Full daily history for the swing and long-term pool and the indices")
        get(indices + members("swing"), "day", day_start)
    if stage in ("minute", "all"):
        say("Minute history for the intraday pool and the indices")
        get(indices + members("intraday"), "minute", date.fromisoformat(data["history_from"]["minute"]))
    return failed


def report_health(store: Store, config: dict, now: datetime, say=print) -> int:
    universe, rules = config["universe"], config["data"]["health"]
    indices = [s.split(":", 1)[1] for s in universe["indices"]]
    broken = 0
    if moved := store.restamp_days(config["data"]["day_bar_known_next_day_at"]):
        say(f"known-at time corrected on {moved} daily rows")
    for interval, pool in (("day", "swing"), ("minute", "intraday")):
        symbols = indices + [r[0] for r in store.query("select symbol from pools where pool = ? order by rank", pool)]
        results = health.check(store, symbols, interval, indices[0], rules, now, no_jump_check=tuple(indices))
        counts = {status: sum(1 for s, _ in results.values() if s == status) for status in ("ok", "stale", "broken")}
        say(f"{interval} data: {counts}")
        notes = [(s, status, message) for s, (status, message) in results.items() if message]
        for symbol, status, message in notes[:20]:
            say(f"  {symbol}: {status}, {message}")
        if len(notes) > 20:
            say(f"  and {len(notes) - 20} more")
        broken += counts["broken"] + counts["stale"]
    return 1 if broken else 0
