"""The local price and data store: one DuckDB file under data/ (never committed).

Times are stored in UTC without a zone. Every row keeps its source and published_at.
"""

import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

# table -> (columns, key)
PRICE = "open double, high double, low double, close double, volume bigint"
TABLES = {
    "candles_day": (f"symbol text, date date, {PRICE}, open_interest bigint, adjusted boolean, source text, published_at timestamp", "symbol, date"),
    "candles_minute": (f"symbol text, ts timestamp, {PRICE}, source text, published_at timestamp", None),  # no key index: ~100 million rows
    "rejected_bars": (f"symbol text, interval text, bar_at timestamp, {PRICE}, source text", "symbol, interval, bar_at"),
    "companies": ("symbol text, name text", "symbol"),
    "coverage": ("symbol text, interval text, from_date date", "symbol, interval"),
    "pools": ("pool text, symbol text, rank integer, median_value double, as_of date", "pool, symbol"),
    "data_health": ("dataset text, as_of timestamp, status text, source text, message text", "dataset"),
    "raw_files": ("file_id text, dataset text, path text, sha256 text, source text, fetched_at timestamp", "file_id"),
    "fundamentals": (
        "symbol text, period_end date, roce_pct double, debt_to_equity double, sales_growth_3y_pct double,"
        " profit_growth_3y_pct double, cash_flow_to_profit double, pledge_pct double, pe double, pb double,"
        " pe_percentile_5y double, roa_pct double, gross_npa_pct double, capital_adequacy_pct double,"
        " loan_growth_pct double, source text, published_at timestamp", "symbol, period_end, published_at"),
    "flows": ("date date, category text, gross_buy double, gross_sell double, net double, provisional boolean, source text, published_at timestamp", "date, category, published_at"),
    "global_series": ("series text, date date, value double, source text, published_at timestamp", "series, date"),
    "macro_releases": ("indicator text, period date, value double, previous double, source text, published_at timestamp", "indicator, period, published_at"),
    "sectors": ("symbol text, sector text, source text, published_at timestamp", "symbol, published_at"),
    "industries": ("symbol text, industry text, source text, published_at timestamp", "symbol, published_at"),
    "shareholding": ("symbol text, quarter_end date, promoter_pct double, institution_pct double, pledge_pct double,"
                     " insider_net_qty bigint, source text, published_at timestamp", "symbol, quarter_end, published_at"),
    "news_items": ("id text, symbol text, title text, url text, tone integer, importance integer, source text, published_at timestamp", "id"),
    "checks": ("symbol text, kind text, source text, published_at timestamp", "symbol, kind, published_at"),  # what was looked up
    "scan_results": ("date date, desk text, symbol text, status text, total double, missing_weight double,"
                     " detail text, config_version text, data_as_of timestamp", "date, desk, symbol"),
    "paper_accounts": ("desk text, cash double, peak double, halted_on date, last_day date, started date", "desk"),
    "paper_orders": ("desk text, symbol text, signal_day date, created_at timestamp, close double, atr double,"
                     " score double, status text, note text", "desk, symbol, signal_day"),
    "paper_levels": ("desk text, symbol text, signal_day date, entry double, stop double, target double",
                     "desk, symbol, signal_day"),
    "paper_positions": ("desk text, symbol text, day date, ref_day date, ref_close double, qty bigint, entry double,"
                        " stop double, first_stop double, target double, atr double, sessions integer, charges double,"
                        " last double, high double", "desk, symbol"),
    "paper_trades": ("desk text, symbol text, entry_day date, exit_day date, qty bigint, entry double, exit double,"
                     " why text, pnl double", "desk, symbol, entry_day"),
    "strategy_orders": ("desk text, symbol text, signal_day date, created_at timestamp, side text, close double,"
                        " stop double, target double, score double, status text, note text", "desk, symbol, signal_day"),
    "intraday_strategy_trades": ("strategy text, day date, symbol text, qty bigint, entry_at timestamp, entry double,"
                                 " exit_at timestamp, exit double, why text, charges double, pnl double",
                                 "strategy, day, symbol"),
    "paper_equity": ("desk text, date date, value double", "desk, date"),
    "paper_forecasts": ("desk text, symbol text, signal_day date, p_target double, p_stop double, ev double,"
                        " passed boolean", "desk, symbol, signal_day"),
    "paper_fills": ("desk text, symbol text, date date, side text, qty bigint, price double, charges double",
                    "desk, symbol, date, side"),
    "paper_requests": ("id text, symbol text, side text, qty bigint, stop double, target double, created_at timestamp,"
                       " status text, note text", "id"),
    "paper_terms": ("id text, term text", "id"),
    "watch_details": ("id text, summary text", "id"),
    "watch_items": ("id text, symbol text, title text, url text, feed text, urgent boolean, view text,"
                    " published_at timestamp, seen_at timestamp", "id"),
    "trade_log": ("desk text, symbol text, day date, kind text, data text, closed boolean", "desk, symbol, day, kind"),
    "paper_snapshots": ("symbol text, day date, bought_at timestamp, price double, data text", "symbol, day"),
    "paper_triggers": ("id text, entry double, trigger_when text, valid_days integer", "id"),
    "intraday_trades": ("day date, symbol text, qty bigint, entry_at timestamp, entry double, exit_at timestamp,"
                        " exit double, why text, charges double, pnl double", "day, symbol, entry_at"),
    "intraday_watch": ("day date, minute timestamp", "day, minute"),
    "sent_alerts": ("key text, sent_at timestamp", "key"),
    "events": ("event_id text, symbol text, type text, date date, source text, published_at timestamp", "event_id"),
}


def utc(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


class Store:
    def __init__(self, path: Path | str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = duckdb.connect(str(path))
        for name, (columns, key) in TABLES.items():
            self.db.execute(f"create table if not exists {name} ({columns}{f', primary key ({key})' if key else ''})")

    @classmethod
    def open_when_free(cls, path, say=print, attempts: int = 80, wait_seconds: int = 30) -> "Store":
        """Only one program can use the database at a time, so wait for the other one to finish."""
        for attempt in range(attempts):
            try:
                return cls(path)
            except duckdb.IOException:
                if attempt == attempts - 1:
                    raise
                if not attempt:
                    say("The database is in use by another run. Waiting for it.")
                time.sleep(wait_seconds)

    def columns(self, table: str) -> list[str]:
        return [row[0] for row in self.db.execute(f"describe {table}").fetchall()]

    def put(self, table: str, rows: list[dict]) -> int:
        """Insert rows, replacing any with the same key."""
        if not rows:
            return 0
        frame = pd.DataFrame(rows, columns=self.columns(table))
        self.db.register("incoming", frame)
        if TABLES[table][1]:
            self.db.execute(f"insert or replace into {table} select * from incoming")
        else:  # minute bars: clear the same stretch of time first, then add
            self.db.execute(f"delete from {table} using (select symbol s, min(ts) a, max(ts) b from incoming group by symbol) "
                            f"where symbol = s and ts between a and b")
            self.db.execute(f"insert into {table} select * from incoming")
        self.db.unregister("incoming")
        return len(rows)

    def set_aside(self, table: str, tolerance: float) -> int:
        """Move impossible price rows out of a candle table. They are kept, not thrown away."""
        interval, key = ("day", "date") if table == "candles_day" else ("minute", "ts")
        bad = (f"open <= 0 or low <= 0 or close <= 0 or volume < 0 or high < greatest(open, close, low) - {float(tolerance)}"
               f" or low > least(open, close, high) + {float(tolerance)}")
        found = self.query(f"select count(*) from {table} where {bad}")[0][0]
        if found:
            self.db.execute("begin")
            self.db.execute(f"insert or replace into rejected_bars select symbol, '{interval}', cast({key} as timestamp), "
                            f"open, high, low, close, volume, source from {table} where {bad}")
            self.db.execute(f"delete from {table} where {bad}")
            self.db.execute("commit")
        return found

    def restamp_days(self, known_next_day_at: str) -> int:
        """Daily rows saved under an earlier, too early rule get the current known-at time."""
        hour, minute = map(int, known_next_day_at.split(":"))
        minutes = 24 * 60 + hour * 60 + minute - 330  # from the day's midnight, in UTC
        due = f"cast(date as timestamp) + interval '{minutes} minutes'"
        found = self.query(f"select count(*) from candles_day where published_at < {due}")[0][0]
        if found:
            self.db.execute(f"update candles_day set published_at = {due} where published_at < {due}")
        return found

    def query(self, sql: str, *values) -> list[tuple]:
        return self.db.execute(sql, list(values)).fetchall()

    def close(self) -> None:
        self.db.close()
