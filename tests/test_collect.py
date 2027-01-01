"""Made-up findings only."""

import json
from datetime import date, datetime, timedelta

import pytest

from engine import config
from engine.news import worklist
from engine.ingest import sectors
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import findings

NOW = datetime(2026, 12, 31, 1, 0, tzinfo=IST)
CONFIG = config.load()


def src(host, quote="", on="2026-12-30", path="a"):
    return {"url": f"https://{host}/{path}", "published_at": on, "quote": quote}


def load(*records):
    store = Store()
    stored, refused = findings.load(store, CONFIG, [json.dumps(r) for r in records], {"INFY"}, NOW)
    return store, stored, refused


FLOW = {"kind": "flows", "category": "FII", "date": "2026-12-30", "net": -1234.5}


def test_two_sites_that_agree_are_enough():
    store, stored, refused = load(FLOW | {"sources": [src("a.example", "FII sold Rs 1,234.50 crore"),
                                                     src("b.example", "net outflow of 1,235 crore")]})
    assert stored == {"flows": 1} and not refused
    assert store.query("select net, provisional from flows") == [(-1234.5, True)]


def test_an_official_site_is_enough_alone():
    _, stored, _ = load({"kind": "macro", "indicator": "repo_rate", "period": "2026-12-05", "value": 5.25,
                         "sources": [src("rbi.org.in", "repo rate at 5.25 per cent", "2026-12-05")]})
    assert stored == {"macro_releases": 1}


@pytest.mark.parametrize("record,reason", [
    (FLOW | {"sources": [src("a.example", "sold 1,234.5")]}, "two sites"),
    (FLOW | {"sources": [src("a.example", "sold 999"), src("b.example", "sold 999")]}, "not in any quoted text"),
    (FLOW | {"sources": [src("www.nseindia.com", "1234.5")]}, "must not be fetched"),
    (FLOW | {"sources": [{"url": "http://a.example/x", "published_at": "2026-12-30"}]}, "https"),
    (FLOW | {"sources": [src("a.example", "1234.5", "2027-01-05")]}, "future"),
    (FLOW | {"net": 999999, "sources": [src("a.example", "999999")]}, "range"),
    ({"kind": "news", "symbol": "XXXX", "title": "t", "tone": 1, "importance": 1, "sources": [src("a.example")]}, "unknown symbol"),
    ({"kind": "news", "symbol": "INFY", "title": "t", "tone": 5, "importance": 1, "sources": [src("a.example")]}, "tone"),
    ({"kind": "news", "symbol": "INFY", "title": "t", "tone": 1, "importance": 1}, "no source"),
    ({"kind": "fundamentals", "symbol": "INFY", "period_end": "2026-03-31", "roce_pct": 30, "sources": [src("a.example")]}, "company"),
    ({"kind": "command", "run": "kite orders place"}, "unknown kind"),
])
def test_refusals(record, reason):
    _, stored, refused = load(record)
    assert stored == {} and reason in refused[0]


def test_news_events_and_checks_are_stored_once():
    news = {"kind": "news", "symbol": "infy", "title": "Wins contract", "tone": 1, "importance": 2, "sources": [src("a.example")]}
    event = {"kind": "event", "symbol": "INFY", "type": "results", "date": "2027-01-14", "sources": [src("a.example", "board meets 14 January")]}
    store, stored, refused = load(news, news, event, {"kind": "check", "symbol": "INFY", "what": "red_flags"})
    assert stored == {"news_items": 1, "events": 1, "checks": 1} and not refused


def test_sectors_are_looked_up_once():
    store = Store()
    store.put("pools", [{"pool": "swing", "symbol": s, "rank": i, "median_value": 1.0, "as_of": date(2026, 12, 30)}
                        for i, s in enumerate(("A", "B"))])
    assert sectors.update(store, NOW, get={"A": "Energy", "B": None}.get, say=lambda line: None) == ["B"]
    assert sectors.update(store, NOW, get={"B": "Utilities"}.__getitem__, say=lambda line: None) == []
    assert store.query("select count(*) from sectors") == [(2,)]


def test_worklist_lists_only_checks_that_are_due():
    store = Store()
    store.put("checks", [{"symbol": "INFY", "kind": kind, "source": "t", "published_at": utc(NOW)}
                         for kind in ("red_flags", "results_date", "news")])
    assert worklist.due(store, CONFIG, ["INFY", "TCS"], NOW) == {"TCS": ["red_flags", "results_date", "news"]}
    assert worklist.due(store, CONFIG, ["INFY"], NOW + timedelta(days=1)) == {"INFY": ["news"]}
    assert len(worklist.due(store, CONFIG, ["INFY"], NOW + timedelta(days=5))["INFY"]) == 3


def test_general_news_has_no_company_and_the_live_program_can_save_it(tmp_path):
    from engine.news import inbox
    store = Store()
    (tmp_path / "inbox").mkdir()
    line = {"kind": "news", "symbol": "MARKET", "title": "Made-up: shares open higher", "tone": 1, "importance": 1,
            "sources": [{"url": "https://example.com/a", "published_at": "2026-12-30", "quote": "Shares opened higher."}]}
    (tmp_path / "inbox" / "findings.jsonl").write_text(json.dumps(line), encoding="utf-8")
    seen = []

    def sleep(seconds):   # the live program's turn comes while the search run waits
        if not seen:
            seen.append(inbox.serve(store, CONFIG, tmp_path, NOW, say=lambda text: None))

    inbox.hand_over("load", tmp_path, say=seen.append, wait=4, sleep=sleep)
    assert store.query("select symbol from news_items") == [("MARKET",)]
    assert not (tmp_path / "inbox" / "request-load").exists()


def test_a_busy_database_hands_the_collect_step_to_the_live_program(monkeypatch):
    import duckdb
    from engine import cli

    def busy(*args, **kwargs):
        raise duckdb.IOException("in use")

    asked = []
    monkeypatch.setattr(cli, "Store", busy)
    monkeypatch.setattr(cli.inbox, "hand_over", lambda step, folder: asked.append(step) or True)
    assert cli.main(["collect", "load"]) == 0 and asked == ["load"]


def test_a_newly_read_report_is_loaded_into_the_database(monkeypatch):
    from engine import cli

    applied = []
    monkeypatch.setattr(cli.cloud, "pull_reports", lambda say=print: None)
    monkeypatch.setattr(cli.reading, "read_new", lambda now, changed=None, say=print: 1)
    monkeypatch.setattr(cli.reading, "states", lambda: {"INFY-FY2026.pdf": {"status": "read"}})
    monkeypatch.setattr(cli.reading, "apply", lambda store, *rest, **kw: applied.append(store) or [])
    store = Store()
    assert cli.read_reports(store, datetime.now(IST), lambda line: None) == 0 and applied == [store]
