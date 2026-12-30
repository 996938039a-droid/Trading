"""Screens on synthetic prices."""

from datetime import date, datetime, timedelta

import pytest

from engine import cli, config
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.screeners import report, screen

NOW = datetime(2026, 12, 30, 8, 15, tzinfo=IST)
LAST = date(2026, 12, 29)


def weekdays(count):
    day, out = LAST, []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day -= timedelta(days=1)
    return out[::-1]


def prices(store, symbol, step, start=1000.0, volume=1_000_000, last_volume=None):
    rows, close = [], start
    days = weekdays(600)
    for i, day in enumerate(days):
        close += step + (0.4 if i % 2 else -0.4)
        rows.append({"symbol": symbol, "date": day, "open": close, "high": close + 1, "low": close - 1, "close": close,
                     "volume": last_volume if last_volume and i == len(days) - 1 else volume, "source": "test",
                     "published_at": utc(datetime.combine(day + timedelta(days=1), datetime.min.time(), IST))})
    store.put("candles_day", rows)


@pytest.fixture
def store():
    s = Store()
    prices(s, "NIFTY 50", 0.5, volume=0)
    prices(s, "INDIA VIX", 0.0, start=15)
    for symbol, step in (("UP", 3.0), ("FLAT", 0.0), ("DOWN", -1.0), ("MILD", 0.2)):
        prices(s, symbol, step, last_volume=5_000_000 if symbol == "UP" else None)
    s.put("pools", [{"pool": pool, "symbol": symbol, "rank": i, "median_value": 1e9, "as_of": LAST}
                    for pool in ("swing", "long_term") for i, symbol in enumerate(("UP", "FLAT", "DOWN", "MILD"), 1)])
    return s


def by_symbol(results):
    return {r.symbol: r for r in results}


def test_missing_inputs_block_the_signal_and_are_named(store):
    market, results = screen.scan(store, config.load(), "swing", NOW)
    up = by_symbol(results)["UP"]
    assert up.status == "watch"
    assert up.missing_weight > 20 and any("missing" in r for r in up.reasons)
    for name in ("india_macro", "flows", "sector", "news", "ownership", "global"):
        assert up.layers[name]["score"] is None and up.layers[name]["missing"]
    assert up.unchecked == ["red flags and NSE surveillance list", "results date"]
    assert up.plan["stop"] < up.plan["entry_about"] < up.plan["target"]
    down = by_symbol(results)["DOWN"]
    assert down.status == "rejected" and any("uptrend" in r for r in down.reasons)
    text = "\n".join(report.scan(market, results, "swing"))
    assert "No signals today" in text and "Market mood:" in text and "UP" in text


def test_data_published_later_changes_nothing(store):
    before = by_symbol(screen.scan(store, config.load(), "swing", NOW)[1])["UP"]
    store.put("events", [{"event_id": "1", "symbol": "UP", "type": "debt_default", "date": LAST, "source": "t",
                          "published_at": utc(NOW + timedelta(hours=1))}])
    after = by_symbol(screen.scan(store, config.load(), "swing", NOW)[1])["UP"]
    assert (before.status, before.total, before.reasons) == (after.status, after.total, after.reasons)


def event(store, kind, day):
    store.put("events", [{"event_id": kind, "symbol": "UP", "type": kind, "date": day, "source": "t",
                          "published_at": utc(NOW - timedelta(days=3))}])


@pytest.mark.parametrize("kind,day", [("debt_default", date(2026, 12, 1)), ("results", date(2027, 1, 1))])
def test_vetoes(store, kind, day):
    event(store, kind, day)
    assert by_symbol(screen.scan(store, config.load(), "swing", NOW)[1])["UP"].status == "vetoed"


def test_long_term_needs_company_figures(store):
    results = by_symbol(screen.scan(store, config.load(), "long_term", NOW)[1])
    assert results["UP"].status == "rejected" and results["UP"].reasons == ["no recent company figures"]
    store.put("fundamentals", [{"symbol": "UP", "period_end": date(2026, 9, 30), "roce_pct": 20, "debt_to_equity": 0.2,
                                "sales_growth_3y_pct": 12, "profit_growth_3y_pct": 12, "cash_flow_to_profit": 0.9,
                                "pledge_pct": 0, "pe_percentile_5y": 40, "source": "t",
                                "published_at": utc(NOW - timedelta(days=30))}])
    up = by_symbol(screen.scan(store, config.load(), "long_term", NOW)[1])["UP"]
    assert up.status == "watch" and len(up.passed) == 7


def test_commands_print(store, capsys, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(cli, "datetime", Clock)
    assert cli.main(["scan", "swing"], store=store) == 0
    assert cli.main(["explain", "up"], store=store) == 0
    assert cli.main(["explain", "NOPE", "long"], store=store) == 0
    out = capsys.readouterr().out
    assert "UP, swing screen" in out and "MISSING, needs" in out and "data is broken: no data" in out
