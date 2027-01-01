"""The picture kept at the time of a buy, on made-up prices."""

from datetime import date, datetime, timedelta

from engine import config
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.paper import snapshots

from test_paper import price

CONFIG = config.load()


def test_a_waiting_buy_is_timed_when_its_price_was_first_reached():
    at = lambda m: datetime(2027, 1, 1, 10, m, tzinfo=IST)
    bars = [{"ts": at(m), "high": 100 + m, "low": 99} for m in range(10)]
    assert snapshots.moment(at(2), (105, "above"), bars, at(0)) == at(5)
    assert snapshots.moment(at(2), None, bars, at(0)) == at(2)
    assert snapshots.moment(datetime(2026, 12, 31, 20, 0, tzinfo=IST), None, bars, at(0)) == at(0)


def test_the_picture_uses_only_candles_from_before_the_buy():
    store = Store()
    first = date(2026, 11, 2)
    for n in range(60):
        price(store, "A", first + timedelta(n), 100 + n, 101 + n, 99 + n, 100 + n)
    seen = snapshots.daily_view(store, CONFIG, "A", first + timedelta(50))
    assert seen["bars"][-1][0] == str(first + timedelta(49)) and len(seen["bars"]) == 50
