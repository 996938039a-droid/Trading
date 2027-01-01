"""Stocks with a red flag on record, for every account that buys.

A flag is an event listed under vetoes in config/rules.yaml (fraud or forensic audit, auditor resignation,
debt default, regulatory ban, surveillance list). No flag does not prove a company is clean.
"""

from datetime import datetime, timedelta

from engine.ingest.store import Store


def flagged(store: Store, config: dict, before: datetime) -> dict:
    """{symbol: what is flagged}, using only what was published by `before` (UTC, as stored)."""
    rules = config["rules"]["vetoes"]
    out = {}
    for symbol, kind, day in store.query("select symbol, type, date from events where published_at >= ? and published_at <= ? "
                                         "order by date", before - timedelta(days=rules["event_counts_for_days"]), before):
        if kind in rules["events"]:
            out[symbol] = f"{kind.replace('_', ' ')} ({day})"
    return out


def cancel_waiting(store: Store, config: dict, now: datetime) -> list[str]:
    """Cancel waiting automatic buys of flagged stocks that are written to fill at a later open."""
    bad, done = flagged(store, config, now), []
    for table in ("strategy_orders", "paper_orders"):
        side = "and side = 'buy'" if table == "strategy_orders" else ""
        for desk, symbol, day in store.query(f"select desk, symbol, signal_day from {table} where status = 'waiting' {side}"):
            if symbol in bad:
                store.query(f"update {table} set status = 'cancelled', note = ? where desk = ? and symbol = ? and signal_day = ?",
                            f"red flag: {bad[symbol]}", desk, symbol, day)
                done.append(f"{desk}: {symbol}")
    return done
