"""Red flags stop automatic buys, on made-up records."""

from datetime import date, datetime

from engine import config
from engine.ingest.store import Store
from engine.news import flags

CONFIG = config.load()


def test_a_flag_cancels_waiting_automatic_buys_only_for_that_stock():
    store = Store()
    store.put("events", [{"event_id": "1", "symbol": "BAD", "type": "surveillance_list", "date": date(2026, 12, 30),
                          "source": "made up", "published_at": datetime(2026, 12, 30, 12)}])
    store.put("strategy_orders", [{"desk": "momentum", "symbol": s, "signal_day": date(2026, 12, 31), "side": side,
                                   "status": "waiting", "note": ""} for s, side in (("BAD", "buy"), ("OK", "buy"), ("BADSELL", "sell"))])
    assert flags.flagged(store, CONFIG, datetime(2026, 12, 29)) == {}
    assert flags.cancel_waiting(store, CONFIG, datetime(2027, 1, 1)) == ["momentum: BAD"]
    assert store.query("select symbol from strategy_orders where status = 'waiting' order by 1") == [("BADSELL",), ("OK",)]
