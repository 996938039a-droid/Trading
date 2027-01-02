"""The VWAP and EMA reel study, on made-up minutes."""

from datetime import datetime, timedelta

from engine import config
from engine.backtest import vwap_ema
from engine.ingest.store import Store

CONFIG = config.load()
RULES = CONFIG["strategies"]["vwap_ema"]


def minute_rows(prices, day=datetime(2019, 3, 1, 9, 15)):
    return [(day + timedelta(minutes=k), p, p, p, p, 100) for k, p in enumerate(prices)]


def test_three_minutes_make_one_candle_and_vwap_restarts_daily():
    first = [(datetime(2019, 3, 1, 9, 15) + timedelta(minutes=k), *v) for k, v in
             enumerate([(10, 12, 9, 11, 100), (11, 13, 11, 12, 100), (12, 12, 8, 9, 200), (9, 9, 9, 9, 100)])]
    second = [(datetime(2019, 3, 4, 9, 15), 20, 20, 20, 20, 5)]
    bars = vwap_ema.candles(first + second, 3)
    assert bars[0][1:7] == (555, 10, 13, 8, 9, 400)
    assert round(bars[0][7], 3) == round((32 / 3 * 100 + 12 * 100 + 29 / 3 * 200) / 400, 3)
    assert bars[-1][7] == 20


def bar(day, at, o, h, low, c, vwap):
    return (day, at, o, h, low, c, 100, vwap)


def test_a_dip_under_vwap_that_pushes_up_is_bought_at_the_next_open_and_left_on_a_close_under_the_average():
    day = datetime(2019, 3, 1).date()
    bars = [bar(day, 570, 100, 100, 100, 100, 100), bar(day, 573, 100, 103, 99, 102, 100),   # the signal
            bar(day, 576, 102, 106, 102, 105, 100), bar(day, 579, 105, 105, 100, 100, 100),  # closes under the EMA
            bar(day, 582, 101, 101, 101, 101, 100)]
    ema, ratio = [101] * 5, [1.0] * 5
    found = vwap_ema.trades(bars, ema, ratio, RULES, CONFIG["costs"], both=False)
    assert len(found) == 1
    assert round(found[0][2], 3) == round(100 * (101 / 102 - 1), 3) and found[0][3] < found[0][2]
    assert vwap_ema.trades(bars, ema, [1.2] * 5, RULES, CONFIG["costs"], both=False) == []     # too jumpy
    assert vwap_ema.signal(bars, ema, ratio, 1, RULES, both=False) == 1
    assert vwap_ema.signal(bars[:2], ema[:2], ratio[:2], 1, RULES, both=False) == 1             # later candles unused


def test_the_study_reports_four_versions():
    prices = [100 + (k % 40 if k % 40 < 20 else 40 - k % 40) * 0.2 for k in range(375)]
    text = vwap_ema.study([("A", minute_rows(prices))], CONFIG)
    assert sum(line.endswith(("PASSES.", "does not pass.")) for line in text) == 4


def test_stored_minutes_are_read_in_indian_time():
    store = Store()
    store.db.execute("insert into candles_minute values ('A', '2019-03-01 03:45', 10, 10, 10, 10, 5, 'test', '2019-03-01 03:46')")
    bars = vwap_ema.candles(vwap_ema.read(store, "A"), 3)
    assert [b[1] for b in bars] == [9 * 60 + 15]
