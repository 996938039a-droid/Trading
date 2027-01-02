"""The PB EMA band study, on made-up candles."""

from datetime import date, timedelta

from engine import config
from engine.backtest import ribbon
from engine.strategies.patterns import Stock

CONFIG = config.load()
RULES = CONFIG["strategies"]["ribbon"]


def stock(rows):
    """rows of (low, high, close)."""
    days = [date(2020, 1, 1) + timedelta(days=k) for k in range(len(rows))]
    return Stock({"date": days, "open": [r[2] for r in rows], "high": [r[1] for r in rows],
                  "low": [r[0] for r in rows], "close": [r[2] for r in rows], "volume": [1000] * len(rows)})


def rising(n=300):
    return [(99 + k, 101 + k, 100 + k) for k in range(n)]


def test_the_band_is_the_average_of_highs_over_that_of_closes():
    s = stock(rising())
    f = ribbon.lines(s, RULES)
    assert f["top"][198] is None and round(f["bottom"][199], 2) == 199.5 and round(f["top"][199], 2) == 200.5
    assert all(a > b for a, b in zip(f["top"][199:], f["bottom"][199:]))


def test_a_touch_that_closes_back_above_is_a_buy_and_a_second_one_is_told_apart():
    rows = rising()
    top = ribbon.lines(stock(rows), RULES)["top"][-1]
    rows.append((top - 1, 401, 400))
    s = stock(rows)
    f, i = ribbon.lines(s, RULES), len(rows) - 1
    found = ribbon.setup(s, f, i, RULES, second=False)
    assert found and found["stop"] < f["bottom"][i] < s.close[i]
    assert ribbon.setup(s, f, i, RULES, second=True) is None              # no earlier touch
    assert ribbon.setup(s, f, i - 1, RULES, second=False) is None         # never reached the band
    rows[-30] = (ribbon.lines(stock(rows), RULES)["top"][-30] - 1, rows[-30][1], rows[-30][2])
    s = stock(rows)
    assert ribbon.setup(s, ribbon.lines(s, RULES), i, RULES, second=True)


def test_later_candles_do_not_change_an_earlier_signal():
    rows = rising()
    rows.append((ribbon.lines(stock(rows), RULES)["top"][-1] - 1, 401, 400))
    i = len(rows) - 1
    short, longer = stock(rows), stock(rows + [(1, 900, 500)] * 5)
    assert ribbon.setup(short, ribbon.lines(short, RULES), i, RULES, False) == \
        ribbon.setup(longer, ribbon.lines(longer, RULES), i, RULES, False)
