"""The owner's own fake account and report uploads, on made-up data."""

from datetime import date, datetime

import pytest

from engine import config, env
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.news import reports
from engine.paper import broker, manual
from engine.publish import cloud

from test_paper import D1, D2, SIGNAL, price

CONFIG = config.load()
quiet = {"say": lambda s: None}


def at(day, hour):
    return datetime.combine(day, datetime.min.time(), IST).replace(hour=hour)


def request(n, side, when, qty=None, symbol="A", **extra):
    return {"id": n, "symbol": symbol, "side": side, "qty": qty, "created_at": when.isoformat(), **extra}


def market(store):
    for day, o in ((SIGNAL, 100), (D1, 101), (D2, 110)):
        price(store, "NIFTY 50", day, o, o + 1, o - 1, o)
        price(store, "A", day, o, o + 1, o - 1, o)


def settle(store, when):
    manual.settle(store, CONFIG, when, **quiet)


def test_fills_only_at_an_open_after_the_request_and_the_ledger_adds_up():
    store = Store()
    market(store)
    settle(store, at(D1, 8))                                   # first run: only marks where it starts
    manual.add(store, [request("1", "buy", at(D1, 8), 100), request("2", "buy", at(D1, 12), 5, symbol="B")])
    settle(store, at(D2, 8))                                   # D1's prices are now known
    held = broker.positions(store, "mine")["A"]
    assert held["entry"] == pytest.approx(101 * 1.001) and held["day"] == D1
    manual.add(store, [request("1", "buy", at(D1, 8), 100), request("3", "sell", at(D1, 20))])   # "1" is not repeated
    settle(store, at(date(2027, 1, 2), 8))
    assert broker.positions(store, "mine") == {}
    [(why, pnl)] = store.query("select why, pnl from paper_trades where desk = 'mine'")
    assert why == "you sold" and pnl > 0 and broker.reconcile(store, CONFIG) == []


def test_late_request_waits_for_a_later_open_and_limits_hold():
    store = Store()
    market(store)
    settle(store, at(D1, 8))
    manual.add(store, [request("1", "buy", at(D1, 10), 10),                   # after D1's open
                       request("2", "buy", at(D1, 8), 10_000, symbol="NIFTY 50"),
                       request("3", "buy", at(D1, 8), 1, symbol="ZZZ"),
                       request("4", "cancel", at(D1, 9), symbol="ZZZ")])
    settle(store, at(D2, 8))
    status = dict(store.query("select id, status || ' ' || note from paper_requests"))
    assert status["1"].startswith("waiting") and "10%" in status["2"] and "cancelled by you" in status["3"]
    settle(store, at(date(2027, 1, 2), 8))
    assert broker.positions(store, "mine")["A"]["day"] == D2


def test_automatic_stop():
    store = Store()
    market(store)
    price(store, "A", D2, 90, 91, 80, 85)
    settle(store, at(D1, 8))
    manual.add(store, [request("1", "buy", at(D1, 8), 10, stop=95.0, target=200.0)])
    settle(store, at(date(2027, 1, 2), 8))
    assert broker.positions(store, "mine") == {}
    assert store.query("select why from paper_trades")[0][0] == "gap below stop" and broker.reconcile(store, CONFIG) == []


def test_uploaded_reports_are_saved_once_and_only_real_pdfs(tmp_path):
    env.ENV.write_text("SUPABASE_URL=https://x.supabase.co\nSUPABASE_SECRET_KEY=sb_secret_test\n")
    files = {"INFY-FY2026.pdf": b"%PDF-1.7", "TCS-FY2026.pdf": b"<html>", "../evil.pdf": b"%PDF"}
    listing = lambda: [{"name": n, "updated_at": "t1"} for n in files]
    fetched = []

    def fetch(name):
        fetched.append(name)
        return files[name]

    for _ in range(2):
        cloud.pull_reports(tmp_path, listing=listing, fetch=fetch, **quiet)
    assert [p.name for p in tmp_path.glob("*.pdf")] == ["INFY-FY2026.pdf"]
    assert fetched.count("INFY-FY2026.pdf") == 1 and "../evil.pdf" not in fetched


def test_pdf_reader_makes_page_numbered_text(tmp_path):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.write(tmp_path / "INFY-FY2026.pdf")
    (tmp_path / "TCS-FY2026.pdf").write_bytes(b"%PDF broken")
    said = []
    assert reports.extract(tmp_path, say=said.append) == ["INFY-FY2026.txt"]
    assert "=== page 1 ===" in (tmp_path / "text" / "INFY-FY2026.txt").read_text()
    assert any("no text" in s for s in said) and any("could not read TCS" in s for s in said)


def test_a_missed_first_run_does_not_skip_the_open():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(SIGNAL, 12), 10)])
    settle(store, at(date(2027, 1, 2), 8))        # the run on D1 morning and D2 morning were both missed
    assert broker.positions(store, "mine")["A"]["day"] == D1 and broker.reconcile(store, CONFIG) == []


def test_your_new_stop_applies_from_the_next_open():
    store = Store()
    market(store)
    price(store, "A", D2, 100, 101, 97, 98)
    settle(store, at(D1, 8))
    manual.add(store, [request("1", "buy", at(D1, 8), 10, stop=90.0, target=200.0),
                       request("2", "update", at(D1, 12), stop=99.0, target=150.0)])
    settle(store, at(date(2027, 1, 2), 8))
    assert broker.positions(store, "mine") == {} and store.query("select exit from paper_trades")[0][0] < 99


def test_a_sell_in_market_hours_fills_at_the_live_price():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(SIGNAL, 12), 10, stop=90.0, target=200.0)])
    settle(store, at(D2, 8))                               # the morning run that fills the buy at D1's open
    manual.add(store, [request("2", "sell", at(D2, 11))])
    bars = [{"open": 101.0, "low": 100.0, "close": 104.0}]
    done = manual.sell_now(store, CONFIG, "A", bars, at(D2, 11).replace(minute=5), say=lambda s: None)
    assert "you sold" in done and broker.positions(store, "mine") == {}
    assert manual.sell_now(store, CONFIG, "A", bars, at(D2, 11).replace(minute=6)) is None and broker.reconcile(store, CONFIG) == []


def test_a_stop_already_reached_counts_before_your_sell():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(SIGNAL, 12), 10, stop=90.0, target=200.0)])
    settle(store, at(D2, 8))
    manual.add(store, [request("2", "sell", at(D2, 11))])
    bars = [{"open": 101.0, "low": 88.0, "close": 104.0}]
    assert "(stop)" in manual.sell_now(store, CONFIG, "A", bars, at(D2, 11).replace(minute=5), say=lambda s: None)
