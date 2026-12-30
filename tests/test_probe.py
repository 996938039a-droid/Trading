"""Synthetic Kite answers only."""

from datetime import date, datetime, timedelta

from engine import config
from engine.ingest import candles, instruments, probe


class FakeKite:
    """A stock listed on 2 January 2003 (daily) with minute bars from 2 February 2015."""

    def resolve(self, symbol):
        return {"matches": [{"instrument_token": 1}]}

    def candles(self, token, interval, start, end):
        first, last = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
        begins = date(2003, 1, 2) if interval == "day" else date(2015, 2, 2)
        day = max(first, begins)
        rows = []
        while day <= min(last, date(2026, 12, 30)):
            rows.append([f"{day}T00:00:00+0530", 100, 101, 99, 100, 10])
            day += timedelta(days=1)
        return {"candles": rows}


def test_probe_reports_dates_and_no_prices():
    lines = []
    probe.run(FakeKite(), {"day": 2000, "minute": 60}, date(2026, 12, 30), say=lines.append)
    text = "\n".join(lines)
    assert "day: oldest bar 2003-01-02" in text and "minute: oldest bar 2015-02-02" in text
    assert "adjusted" in text and "100" not in text.replace("2000", "")


def test_windows_cover_every_day_once():
    pieces = list(candles.windows(date(2026, 1, 1), date(2026, 3, 15), 30))
    assert pieces[0] == (date(2026, 1, 1), date(2026, 1, 30)) and pieces[-1][1] == date(2026, 3, 15)
    assert sum((b - a).days + 1 for a, b in pieces) == 74


def test_bars_are_read_and_dated_without_look_ahead():
    bar = candles.parse({"candles": [["2026-12-29T00:00:00+0530", 1, 2, 1, 2, 5]]})[0]
    known = candles.known_at(bar["ts"], "day", "16:00")
    assert known == datetime(2026, 12, 29, 16, 0, tzinfo=candles.IST)


def row(symbol, name="A COMPANY", segment="NSE", kind="EQ"):
    return {"exchange": "NSE", "tradingsymbol": symbol, "name": name, "segment": segment, "instrument_type": kind}


def test_only_company_shares_are_kept():
    rows = [row("INFY"), row("BAJAJ-AUTO"), row("MCDOWELL-N"), row("HDFCAMC", "HDFC AMC"), row("ABC-BE"), row("XYZ-N1"), row("NIFTYBEES"),
            row("LIQUIDCASE"), row("MON100", "SOME ETF"),
            row("AXISGOINAV", "AXISGOLD NAV"), row("BANKCASE", "ZERODHAAMC - BANKCASE"), row("SBIMID150", "SBIAMC-SBIMID150"), row("NIFTY 50", segment="INDICES")]
    rules = config.load()["universe"]["stocks_only"]
    kept = [r["tradingsymbol"] for r in instruments.stocks({r["tradingsymbol"]: r for r in rows}, rules)]
    assert kept == ["BAJAJ-AUTO", "HDFCAMC", "INFY", "MCDOWELL-N"]


def test_list_is_built_with_search_only():
    class Searching:
        asked = []

        def search(self, text, limit):
            self.asked.append(text)
            return {"matches": [row("INFY")]}

    assert list(instruments.all_nse(Searching())) == ["INFY"]
    assert len(Searching.asked) == 36
