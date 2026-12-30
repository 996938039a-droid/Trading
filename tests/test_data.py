"""Synthetic prices and a fake Kite. Nothing here touches a network or an account."""

from datetime import date, datetime, timedelta

import pytest

from engine import cli, config
from engine.ingest import history, imports, run, world
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.quality import health
from engine.kite import KiteError, SessionExpired

NOW = datetime(2026, 12, 30, 20, 0, tzinfo=IST)
SETTINGS = config.load()["data"]


class FakeKite:
    def __init__(self, factor=1.0):
        self.factor, self.asked, self.fail = factor, [], {}

    def candles(self, token, interval, start, end):
        self.asked.append((token, interval, start[:10]))
        if token in self.fail:
            raise self.fail[token]
        day, last, rows = date.fromisoformat(start[:10]), date.fromisoformat(end[:10]), []
        day = max(day, date(2026, 1, 1))
        while day <= min(last, NOW.date()):
            price = 100 * self.factor
            clock = "09:15:00" if interval == "minute" else "00:00:00"
            rows.append([f"{day}T{clock}+0530", price, price + 1, price - 1, price, 1000 * token])
            day += timedelta(days=1)
        return {"candles": rows}

    def search(self, text, limit):
        names = {"AAA": 1, "BBB": 2, "CCC": 3, "NIFTY 50": 8, "INDIA VIX": 9}
        return {"matches": [{"exchange": "NSE", "tradingsymbol": s, "name": s, "instrument_token": t,
                             "segment": "INDICES" if t > 7 else "NSE", "instrument_type": "EQ"} for s, t in names.items()]}


def count(store, symbol, table="candles_day"):
    return store.query(f"select count(*) from {table} where symbol = ?", symbol)[0][0]


def update(store, kite, now=NOW, start=date(2026, 1, 1)):
    return history.update(store, kite, "AAA", 1, "day", start, SETTINGS, now)


def test_second_run_only_rereads_recent_days():
    store, kite = Store(), FakeKite()
    update(store, kite)
    total = count(store, "AAA")
    kite.asked.clear()
    update(store, kite)
    assert count(store, "AAA") == total
    newest = NOW.date() - timedelta(days=1)  # today is not final yet
    assert [a[2] for a in kite.asked] == [str(newest - timedelta(days=SETTINGS["overlap_days"]))]


def test_longer_history_is_fetched_after_a_short_first_pass():
    store, kite = Store(), FakeKite()
    update(store, kite, start=date(2026, 7, 1))
    update(store, kite, start=date(2026, 1, 1))
    assert count(store, "AAA") == 363


def test_adjusted_prices_replace_the_whole_history():
    store = Store()
    update(store, FakeKite())
    update(store, FakeKite(factor=0.5))
    assert store.query("select distinct close from candles_day") == [(50.0,)]


def test_a_day_is_stored_only_after_its_close_is_final():
    store = Store()
    newest = "select max(date) from candles_day"
    update(store, FakeKite())  # 20:00 on the day itself
    assert store.query(newest)[0][0] == date(2026, 12, 29)
    update(store, FakeKite(), now=datetime(2026, 12, 31, 0, 35, tzinfo=IST))
    assert store.query(newest)[0][0] == date(2026, 12, 30)


def test_a_corrected_newest_close_does_not_reload_everything():
    store, kite = Store(), FakeKite()
    update(store, kite)
    store.query("update candles_day set close = 90 where date = ?", date(2026, 12, 29))
    kite.asked.clear()
    update(store, kite)
    assert len(kite.asked) == 1
    assert store.query("select close from candles_day where date = ?", date(2026, 12, 29)) == [(100.0,)]


def test_one_bad_symbol_is_reported_but_lost_session_stops():
    store, kite = Store(), FakeKite()
    kite.fail = {2: KiteError("InputException: no")}
    failed = history.update_many(store, kite, [("AAA", 1), ("BBB", 2), ("CCC", 3)], "day",
                                 date(2026, 12, 1), SETTINGS, NOW, say=lambda line: None)
    assert failed == ["BBB"] and count(store, "CCC") > 0
    kite.fail = {1: SessionExpired("sign in")}
    with pytest.raises(SessionExpired):
        history.update_many(store, kite, [("AAA", 1)], "day", date(2026, 12, 1), SETTINGS, NOW)


def test_fetch_ranks_downloads_and_passes_the_health_gate():
    loaded = config.load()
    loaded["universe"]["pools"] = {"intraday": 1, "swing": 2, "long_term": 2}
    store, quiet = Store(), lambda line: None
    assert run.fetch(store, FakeKite(), loaded, NOW, say=quiet) == []
    assert store.query("select symbol from pools where pool = 'swing' order by rank") == [("CCC",), ("BBB",)]
    assert count(store, "NIFTY 50") > 300 and count(store, "CCC", "candles_minute") > 300
    assert count(store, "AAA", "candles_minute") == 0
    assert run.report_health(store, loaded, NOW, say=quiet) == 0
    store.query("update candles_day set high = 0 where symbol = 'CCC' and date = ?", date(2026, 12, 28))
    store.query("delete from candles_day where symbol = 'BBB' and date > ?", date(2026, 12, 1))
    assert run.report_health(store, loaded, NOW, say=quiet) == 1
    status = dict(store.query("select dataset, status from data_health"))
    assert status["candles_day:CCC"] == "broken" and status["candles_day:BBB"] == "stale"


def test_old_impossible_rows_are_set_aside_not_fatal():
    loaded, store = config.load(), Store()
    update(store, FakeKite())
    history.update(store, FakeKite(), "NIFTY 50", 8, "day", date(2026, 1, 1), SETTINGS, NOW)
    store.query("update candles_day set open = 0, low = 0 where symbol = 'AAA' and date = ?", date(2026, 3, 2))
    store.query("update candles_day set high = high - 1.01 where symbol = 'AAA' and date = ?", date(2026, 4, 1))
    result = health.check(store, ["AAA"], "day", "NIFTY 50", loaded["data"]["health"], NOW)
    assert result["AAA"] == ("ok", "1 old impossible rows set aside")  # the 0.01 miss is kept
    assert count(store, "AAA") == 362
    assert store.query("select count(*) from rejected_bars") == [(1,)]


def test_closing_price_check(capsys):
    store = Store()
    update(store, FakeKite())

    class Resolving(FakeKite):
        def resolve(self, symbol):
            return {"matches": [{"instrument_token": 1}]}

    assert cli.check_closes(store, Resolving(), ["AAA"], NOW) == 0
    assert cli.check_closes(store, Resolving(factor=2), ["AAA"], NOW) == 1
    assert "DIFFERENT" in capsys.readouterr().out


def write(tmp_path, text):
    path = tmp_path / "in.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_fundamentals_import_keeps_blanks_empty(tmp_path):
    store = Store()
    path = write(tmp_path, "symbol,period_end,roce_pct,pledge_pct,source,published_at\nINFY,2026-09-30,31.5,,report,2026-10-15\n")
    assert imports.load(store, "fundamentals", path, NOW) == 1
    assert store.query("select roce_pct, pledge_pct, source from fundamentals") == [(31.5, None, "report")]


@pytest.mark.parametrize("line", [
    "INFY,2026-09-30,x,report,2026-10-15",    # not a number
    "INFY,2026-09-30,1,,2026-10-15",          # no source
    "INFY,2026-09-30,1,report,2027-01-01",    # published in the future
    "INFY,2026-09-30,1,report,2026-09-01",    # published before the period ended
])
def test_import_refuses_the_whole_file(tmp_path, line):
    store = Store()
    good = "TCS,2026-09-30,1,report,2026-10-15"
    path = write(tmp_path, f"symbol,period_end,roce_pct,source,published_at\n{good}\n{line}\n")
    with pytest.raises(imports.BadFile, match="line 3"):
        imports.load(store, "fundamentals", path, NOW)
    assert store.query("select count(*) from fundamentals") == [(0,)]


def test_world_series_are_known_only_the_next_morning():
    store = Store()

    def get(ticker, start):
        if ticker == "^VIX":
            raise RuntimeError("blocked")
        return [(date(2026, 12, 29), 1.0), (date(2026, 12, 30), 2.0)]

    failed = world.update(store, SETTINGS, NOW, get=get, say=lambda line: None)
    assert failed == ["us_vix"]
    assert store.query("select max(date) from global_series")[0][0] == date(2026, 12, 29)


def test_minute_bars_are_not_doubled_on_a_second_run():
    store, kite = Store(), FakeKite()
    for _ in range(2):
        history.update(store, kite, "AAA", 1, "minute", date(2026, 12, 1), SETTINGS, NOW)
    assert store.query("select count(*), count(distinct ts) from candles_minute") == [(30, 30)]


def test_old_known_at_times_are_moved_later():
    store = Store()
    update(store, FakeKite())
    right = store.query("select published_at from candles_day order by date")
    store.query("update candles_day set published_at = cast(date as timestamp) + interval '630 minutes'")
    assert store.restamp_days(SETTINGS["day_bar_known_next_day_at"]) == len(right)
    assert store.query("select published_at from candles_day order by date") == right
    assert store.restamp_days(SETTINGS["day_bar_known_next_day_at"]) == 0


def test_a_stock_new_to_a_pool_gets_its_full_history():
    loaded = config.load()
    loaded["universe"]["pools"] = {"intraday": 1, "swing": 1, "long_term": 1}
    store, quiet = Store(), lambda line: None
    run.fetch(store, FakeKite(), loaded, NOW, say=quiet)  # CCC is the only member
    store.query("delete from coverage where symbol = 'CCC'")
    store.query("delete from candles_day where symbol = 'CCC' and date < ?", date(2026, 6, 1))
    store.query("delete from candles_minute where symbol = 'CCC'")
    assert run.fetch(store, FakeKite(), loaded, NOW, "rank", say=quiet) == []
    assert count(store, "CCC") > 300 and count(store, "CCC", "candles_minute") > 300
