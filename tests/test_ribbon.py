"""The PB EMA band study, on made-up candles."""

from datetime import date, timedelta

from engine import config
from engine.strategies.patterns import Stock, band_lines, exit_signal, pb_ema

CONFIG = config.load()
RULES = CONFIG["strategies"]["daily"]["pb_ema"]
FIRST, SECOND = RULES | {"second_touch": False}, RULES | {"second_touch": True}


def stock(rows):
    """rows of (low, high, close)."""
    days = [date(2020, 1, 1) + timedelta(days=k) for k in range(len(rows))]
    return Stock({"date": days, "open": [r[2] for r in rows], "high": [r[1] for r in rows],
                  "low": [r[0] for r in rows], "close": [r[2] for r in rows], "volume": [1000] * len(rows)})


def rising(n=300):
    return [(99 + k, 101 + k, 100 + k) for k in range(n)]


def test_the_band_is_the_average_of_highs_over_that_of_closes():
    s = stock(rising())
    f = band_lines(s, 200)
    assert f["top"][198] is None and round(f["bottom"][199], 2) == 199.5 and round(f["top"][199], 2) == 200.5
    assert all(a > b for a, b in zip(f["top"][199:], f["bottom"][199:]))


def test_a_touch_that_closes_back_above_is_a_buy_and_a_second_one_is_told_apart():
    rows = rising()
    top = band_lines(stock(rows), 200)["top"][-1]
    rows.append((top - 1, 401, 400))
    s = stock(rows)
    f, i = band_lines(s, 200), len(rows) - 1
    found = pb_ema(s, i, FIRST)
    assert found and found["stop"] < f["bottom"][i] < s.close[i]
    assert pb_ema(s, i, SECOND) is None              # no earlier touch
    assert pb_ema(s, i - 1, FIRST) is None         # never reached the band
    rows[-30] = (band_lines(stock(rows), 200)["top"][-30] - 1, rows[-30][1], rows[-30][2])
    s = stock(rows)
    assert pb_ema(s, i, SECOND)


def test_later_candles_do_not_change_an_earlier_signal():
    rows = rising()
    rows.append((band_lines(stock(rows), 200)["top"][-1] - 1, 401, 400))
    i = len(rows) - 1
    short, longer = stock(rows), stock(rows + [(1, 900, 500)] * 5)
    assert pb_ema(short, i, FIRST) == pb_ema(longer, i, FIRST)


def test_the_account_sells_only_on_a_close_below_the_band():
    above, below = stock(rising()), stock(rising() + [(100, 200, 150)])
    assert exit_signal("pb_ema", above, len(above.close) - 1, RULES) is None
    assert exit_signal("pb_ema", below, len(below.close) - 1, RULES) == "closed below the band"
