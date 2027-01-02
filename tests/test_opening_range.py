"""The opening-range reel study, on made-up minutes."""

from datetime import datetime, timedelta

from engine import config
from engine.backtest import opening_range as study
from engine.ingest.store import Store

CONFIG = config.load()
RULES = CONFIG["strategies"]["opening_range"]
A, B = RULES["original"], RULES["improved"]
RANGE = [(555 + k, 100, 102, 98, 100) for k in range(15)]             # 09:15 to 09:29, 98 to 102


def flat(start, n, price):
    return [(start + k, price, price, price, price) for k in range(n)]


def test_the_retest_is_filled_at_the_broken_level_and_reaches_twice_the_risk():
    bars = RANGE + flat(570, 5, 103) + [(575, 103, 103, 102, 102.5), (576, 103, 111, 103, 110)]
    assert study.one_day(bars, 0, A, RULES, both=False) == (1, 102, 110)       # risk 4, target 102 + 8
    assert study.one_day(RANGE + flat(570, 20, 103), 0, A, RULES, False) is None   # never came back


def test_entering_on_the_break_needs_the_trend_and_uses_three_quarters_of_the_range():
    bars = RANGE + flat(570, 5, 103) + [(575, 103, 113, 103, 112)]
    assert study.one_day(bars, 1, B, RULES, False) == (1, 103, 112)            # risk 3, target 103 + 9
    assert study.one_day(bars, -1, B, RULES, False) is None
    assert study.one_day(RANGE + flat(570, 5, 103) + [(575, 103, 120, 99, 100)], 1, B, RULES, False) == (1, 103, 100)  # stop first


def test_a_fall_is_only_traded_both_ways_and_open_trades_close_at_ten_past_three():
    bars = RANGE + flat(570, 5, 97) + flat(575, 5, 96) + [(910, 95, 95, 95, 95)]
    assert study.one_day(bars, -1, B, RULES, False) is None
    assert study.one_day(bars, -1, B, RULES, True) == (-1, 96, 95)


def test_the_trend_uses_only_earlier_days():
    day = datetime(2019, 3, 1).date()
    rising = [(day + timedelta(days=k), [(915, 100 + k, 100 + k, 100 + k, 100 + k)]) for k in range(11)]
    today = (day + timedelta(days=11), RANGE + flat(570, 5, 103) + flat(575, 5, 104))
    assert study.trades(rising + [today], B, RULES, None, False)[0][1] == 1


def test_stored_minutes_are_read_in_indian_time_and_the_study_reports_both_parts():
    store = Store()
    store.db.execute("insert into candles_minute values ('A', '2019-03-01 03:45', 10, 10, 10, 10, 0, 'test', '2019-03-01 03:46')")
    rows = study.read(store, "A")
    assert study.days_of(rows)[0][1][0][0] == 555
    start = datetime(2019, 3, 1, 9, 15)
    made = [(start + timedelta(minutes=k), 100, 101, 99, 100 + (k > 30) * 3) for k in range(360)]
    text = study.study([("A", made)], made, CONFIG)
    assert sum(line.endswith(("PASSES.", "does not pass.")) for line in text) == 4
    assert sum("beyond luck." in line for line in text) == 4
