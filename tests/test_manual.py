"""The owner's own fake account and report uploads, on made-up data."""

from datetime import date, datetime, time, timedelta

import pytest

from engine import config, env, live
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
    assert status["1"].startswith("waiting") and "not enough fake cash" in status["2"] and "cancelled by you" in status["3"]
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


def quote(last, low=None, open_=101.0):
    return {"last": last, "open": open_, "high": max(last, open_), "low": low if low is not None else min(last, open_)}


def test_a_buy_in_market_hours_fills_at_once_and_is_not_stopped_by_earlier_prices():
    store = Store()
    market(store)
    price(store, "A", D2, 100, 112, 80, 105)
    manual.add(store, [request("1", "buy", at(D2, 11), 10, stop=90.0, target=200.0)])
    manual.tick(store, CONFIG, {"A": quote(104.0, low=80.0)}, at(D2, 11).replace(minute=1), **quiet)
    held = broker.positions(store, "mine")["A"]
    assert held["day"] == D2 and held["entry"] == pytest.approx(104.104) and broker.reconcile(store, CONFIG) == []
    settle(store, at(date(2027, 1, 2), 8))       # the day's low of 80 came before the buy
    assert "A" in broker.positions(store, "mine")


def test_sells_and_stops_in_market_hours():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(SIGNAL, 12), 10, stop=90.0, target=200.0)])
    settle(store, at(D2, 8))
    done = manual.tick(store, CONFIG, {"A": quote(104.0, low=88.0)}, at(D2, 11), **quiet)
    assert "(stop)" in done[0] and broker.positions(store, "mine") == {} and broker.reconcile(store, CONFIG) == []
    manual.add(store, [request("2", "buy", at(D2, 12), 10)])
    assert "already traded today" in manual.tick(store, CONFIG, {"A": quote(104.0)}, at(D2, 13), **quiet)[0]


def test_a_request_made_before_the_open_waits_for_the_morning_run():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(D2, 8), 10)])
    assert manual.tick(store, CONFIG, {"A": quote(104.0)}, at(D2, 11), **quiet) == []


def test_live_round_reads_quotes_and_publishes(tmp_path):
    env.ENV.write_text("")

    class Client:
        def ohlc(self, instruments):
            return {"data": {i: {"last_price": 104.0, "ohlc": {"open": 101.0, "high": 103.0, "low": 100.0, "close": 99.0}}
                             for i in instruments}}

    store = Store()
    market(store)
    manual.from_file(store, tmp_path)
    (tmp_path / "fake_orders.json").write_text(__import__("json").dumps([request("1", "buy", at(D2, 11), 10)]))
    assert live.tick(store, Client(), CONFIG, tmp_path, at(D2, 11).replace(minute=2), say=lambda s: None)
    sent = __import__("json").loads((tmp_path / "publish" / "live.json").read_text())
    assert sent["mine"]["holdings"][0]["symbol"] == "A" and sent["prices"]["A"]["high"] == 104.0
    assert not live.tick(store, Client(), CONFIG, tmp_path, at(D2, 16), say=lambda s: None)


def test_live_prices_wait_for_your_sign_in_and_give_up_at_the_close():
    times = iter([at(D2, 9), at(D2, 10)])

    class Client:
        calls = 0

        def doctor(self):
            self.calls += 1
            return {"ok": True, "api": {"ok": self.calls > 1}}

    shown = []
    assert live.wait_for_sign_in(Client(), CONFIG, say=lambda s: None, clock=lambda: next(times), sleep=lambda s: None,
                                 notify=lambda: shown.append(1))
    assert shown == [1]
    assert not live.wait_for_sign_in(Client(), CONFIG, say=lambda s: None, clock=lambda: at(D2, 16))


def test_a_stop_change_applies_at_once_and_ignores_earlier_prices():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(SIGNAL, 12), 10, stop=90.0, target=200.0)])
    settle(store, at(D2, 8))
    manual.add(store, [request("2", "update", at(D2, 11), stop=100.0, target=150.0)])
    manual.tick(store, CONFIG, {"A": quote(104.0, low=95.0)}, at(D2, 11).replace(minute=1), **quiet)
    assert broker.positions(store, "mine")["A"]["stop"] == 100.0
    manual.tick(store, CONFIG, {"A": quote(104.0, low=95.0)}, at(D2, 12), **quiet)
    assert "A" in broker.positions(store, "mine")           # the low of 95 came before the change
    manual.add(store, [request("3", "update", at(D2, 13), stop=120.0, target=150.0)])
    assert "not changed" in manual.tick(store, CONFIG, {"A": quote(104.0)}, at(D2, 13).replace(minute=1), **quiet)[0]


def test_an_approved_pick_is_bought_only_when_the_price_reaches_the_entry():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(D2, 8), 10, stop=90.0, target=130.0, entry=105.0, trigger_when="above")])
    settle(store, at(D2, 9))                      # the morning run leaves it alone
    assert manual.tick(store, CONFIG, {"A": quote(103.0)}, at(D2, 10), **quiet) == []
    assert manual.tick(store, CONFIG, {"A": quote(108.0)}, at(D2, 10), **quiet) == []        # jumped too far past it
    assert "bought" in manual.tick(store, CONFIG, {"A": quote(105.5)}, at(D2, 11), **quiet)[0]
    assert broker.reconcile(store, CONFIG) == []


def test_an_intraday_approval_is_sold_the_same_day_and_an_old_one_expires():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(D2, 10), 10, entry=104.0, trigger_when="above", valid_days=0, stop=100.0, target=120.0)])
    manual.tick(store, CONFIG, {"A": quote(104.2)}, at(D2, 11), **quiet)
    assert "end of day" in manual.tick(store, CONFIG, {"A": quote(106.0)}, at(D2, 15).replace(minute=11), **quiet)[0]
    manual.add(store, [request("2", "buy", at(SIGNAL, 10), 10, symbol="B", entry=104.0, trigger_when="above", valid_days=1)])
    manual.tick(store, CONFIG, {}, at(D2, 11), **quiet)
    assert store.query("select status from paper_requests where id = '2'") == [("cancelled",)]


def test_a_buy_carries_its_trade_type_and_an_intraday_one_is_sold_the_same_day():
    for term, name, sold_same_day in (("intraday", "Intraday", True), (None, "Own buy", False)):
        store = Store()
        market(store)
        manual.add(store, [request("1", "buy", at(D2, 10), 10, term=term)])
        [bought] = manual.tick(store, CONFIG, {"A": quote(104.0)}, at(D2, 11), **quiet)
        assert bought.startswith(f"[{name}] Fake bought") and manual.label(store, CONFIG, "mine", "A") == name
        later = manual.tick(store, CONFIG, {"A": quote(105.0)}, at(D2, 15).replace(minute=11), **quiet)
        assert bool(later) == sold_same_day


def test_cancel_works_in_market_hours_before_the_price_gets_there():
    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(D2, 10), 10, entry=110.0, trigger_when="above", valid_days=5),
                       request("2", "cancel", at(D2, 11))])
    assert manual.tick(store, CONFIG, {"A": quote(111.0)}, at(D2, 12), **quiet) == []
    assert store.query("select status from paper_requests order by id") == [("cancelled",), ("done",)]


def test_a_buy_over_the_one_stock_limit_still_fills_because_you_were_warned():
    store = Store()
    market(store)
    price(store, "B", D1, 101, 102, 100, 101)
    manual.add(store, [request("1", "buy", at(D2, 10), 600, entry=104.0, trigger_when="above", valid_days=0),
                       request("2", "buy", at(D2, 10), 600, symbol="B")])
    manual.tick(store, CONFIG, {"A": quote(104.5), "B": quote(104.5)}, at(D2, 11), **quiet)
    found = dict(store.query("select symbol, status from paper_requests"))
    assert found["A"] == "filled" and found["B"] == "filled"          # an auto-buy and a plain fake buy alike


def test_keeping_an_intraday_buy_stops_the_sale_at_the_end_of_the_day():
    store = Store()
    market(store)
    late = at(D2, 15).replace(minute=11)
    manual.add(store, [request("1", "buy", at(D2, 10), 10, entry=104.0, trigger_when="above", valid_days=0,
                               stop=100.0, target=120.0, term="intraday")])
    manual.tick(store, CONFIG, {"A": quote(104.2)}, at(D2, 11), **quiet)
    manual.add(store, [request("2", "update", at(D2, 14), term="swing")])
    manual.tick(store, CONFIG, {"A": quote(106.0)}, late, **quiet)       # the tap and 3:10 arrive together
    assert "A" in broker.positions(store, "mine") and manual.term_of(store, "A") == "swing"
    manual.add(store, [request("3", "update", late, term="intraday")])
    manual.tick(store, CONFIG, {"A": quote(106.0)}, late.replace(minute=12), **quiet)
    manual.tick(store, CONFIG, {"A": quote(106.0)}, late.replace(minute=13), **quiet)
    assert "A" not in broker.positions(store, "mine")


def test_a_same_day_round_trip_is_charged_at_intraday_rates_and_old_ones_are_corrected():
    from engine.backtest.costs import delivery, intraday

    store = Store()
    market(store)
    manual.add(store, [request("1", "buy", at(D2, 10), 100, term="intraday")])
    manual.tick(store, CONFIG, {"A": quote(104.0)}, at(D2, 11), **quiet)
    manual.tick(store, CONFIG, {"A": quote(106.0)}, at(D2, 15).replace(minute=11), **quiet)
    fees = dict(store.query("select side, charges from paper_fills where desk = 'mine'"))
    qty, entry, out, pnl = store.query("select qty, entry, exit, pnl from paper_trades where desk = 'mine'")[0]
    assert fees["buy"] == intraday(qty * entry, "buy", CONFIG["costs"])["total"]
    assert abs(pnl - (qty * (out - entry) - sum(fees.values()))) < 0.01
    cash = broker.account(store, "mine", CONFIG)["cash"]
    assert abs(cash - (broker.account(Store(), "mine", CONFIG)["cash"] + pnl)) < 0.01
    # as an older version recorded it
    old = {s: delivery(qty * p, s, CONFIG["costs"])["total"] for s, p in (("buy", entry), ("sell", out))}
    extra = sum(old.values()) - sum(fees.values())
    for side, fee in old.items():
        store.query("update paper_fills set charges = ? where side = ?", fee, side)
    store.query("update paper_trades set pnl = pnl - ?", extra)
    store.query("update paper_accounts set cash = cash - ?", extra)
    assert manual.restate_charges(store, CONFIG) == 1 and manual.restate_charges(store, CONFIG) == 0
    assert abs(broker.account(store, "mine", CONFIG)["cash"] - cash) < 0.01


def test_opened_pages_are_built_outside_market_hours(monkeypatch, tmp_path):
    from engine import live

    store = Store()
    market(store)
    manual.add(store, [request("c1", "chart", at(D2, 18))])
    built = []
    monkeypatch.setattr(live.cloud, "pull_orders", lambda *a, **k: None)
    monkeypatch.setattr(live.documents, "analyse", lambda s, c, wanted, *a: (built.extend(wanted) or {}, None))
    live.build_asked(store, CONFIG, tmp_path, at(D2, 18), **quiet)
    live.build_asked(store, CONFIG, tmp_path, at(D2, 18), **quiet)
    assert built == ["A"]


def test_the_close_is_saved_provisionally_and_checked_an_hour_later(tmp_path, monkeypatch):
    env.ENV.write_text("")

    class Client:
        calls = 0

        def ohlc(self, instruments):
            self.calls += 1
            return {"data": {i: {"last_price": 103.0 + self.calls, "ohlc": {"open": 101.0, "high": 103.0, "low": 100.0, "close": 99.0}}
                             for i in instruments if i != "NSE:GONE"}}

    store = Store()
    market(store)
    store.put("pools", [{"pool": "swing", "symbol": s, "rank": n} for n, s in enumerate(("A", "GONE"))])
    store.put("companies", [{"symbol": "SMALL", "name": "Small Co"}])
    price(store, "SMALL", D2, 10, 11, 9, 10)
    rest = []
    monkeypatch.setattr(live.run, "fetch", lambda *a, **k: rest.append(a[4]) or [])
    read = lambda: __import__("json").loads((tmp_path / "publish" / "live.json").read_text())
    saturday = at(D2, 11) + timedelta(days=(5 - D2.weekday()) % 7)
    assert live.close_prices(store, Client(), CONFIG, tmp_path, saturday, say=lambda s: None) == ["GONE"]
    sent = read()
    friday = saturday.date() - timedelta(days=1)
    assert sent["date"] == str(friday) and sent["as_of"].startswith(f"{friday}T15:30")
    assert sent["closing"] == "provisional" and sent["prices"]["A"]["last"] == 104.0 and "SMALL" not in sent["prices"]
    others = __import__("json").loads((tmp_path / "publish" / "closes.json").read_text())
    assert others["date"] == str(friday) and list(others["prices"]) == ["SMALL"]

    now, client, told = [at(D2, 15).replace(minute=30)], Client(), []
    monkeypatch.setattr(live, "build_asked", lambda *a, **k: None)
    monkeypatch.setattr(live.telegram, "once", lambda store_, key, text, *a, **k: told.append(text))

    def sleep(seconds):
        now[0] += timedelta(minutes=20)

    live.after_close(store, client, CONFIG, tmp_path, say=lambda s: None, clock=lambda: now[0], sleep=sleep)
    assert rest == ["allstocks"] and client.calls == 4 and read()["prices"]["A"]["last"] == 106.0 and now[0].time() >= time(16, 30)
    assert told == ["No closing price for 1 stocks: GONE"]


def test_a_few_small_stocks_without_a_price_raise_no_alert(tmp_path):
    env.ENV.write_text("")

    class Client:
        def ohlc(self, instruments):
            return {"data": {i: {"last_price": 10.0, "ohlc": {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0}}
                             for i in instruments if i != "NSE:S0"}}

    store = Store()
    market(store)
    store.put("pools", [{"pool": "swing", "symbol": "A", "rank": 0}])          # something for the first list
    for n in range(20):
        store.put("companies", [{"symbol": f"S{n}", "name": f"Small {n}"}])
        price(store, f"S{n}", D2, 10, 11, 9, 10)
    assert live.close_prices(store, Client(), CONFIG, tmp_path, at(D2, 16), say=lambda s: None) == []
