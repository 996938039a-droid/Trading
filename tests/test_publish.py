"""Ledger, kill switch, alerts, publishing, backups and the local web server, on made-up data."""

import json
import threading
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta
from functools import partial
from http.server import ThreadingHTTPServer

import pytest

from engine import config, control, env, jobs
from engine.alerts import push
from engine.alerts import telegram
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.paper import broker
from engine.publish import cloud, documents, server

from test_paper import D1, D2, order, price, settle, SIGNAL
from test_screens import NOW, prices

CONFIG = config.load()


def test_cash_plus_holdings_matches_the_ledger():
    store = Store()
    price(store, "A", SIGNAL, 100, 101, 99, 100)
    price(store, "A", D1, 101, 102, 100, 101)
    price(store, "A", D2, 95, 96, 80, 85)
    order(store)
    settle(store, [D1])
    assert broker.reconcile(store, CONFIG) == []
    settle(store, [D2])
    assert broker.reconcile(store, CONFIG) == []
    store.query("update paper_accounts set cash = cash + 1 where desk = 'current'")
    assert "ledger says" in broker.reconcile(store, CONFIG)[0]


def test_kill_switch_stops_new_orders(tmp_path):
    assert not control.paused()
    control.set_paused(True)
    assert control.paused()
    control.STATE.write_text("garbled")
    assert control.paused()


def test_alerts_go_once_and_only_the_owner_can_pause():
    env.ENV.write_text("TELEGRAM_BOT_TOKEN=abc\nTELEGRAM_CHAT_ID=42\n")
    sent, store = [], Store()

    def api(token, method, fields):
        sent.append((method, fields))
        if method == "getUpdates" and "offset" not in fields:
            return {"result": [{"update_id": 1, "message": {"chat": {"id": 7}, "text": "/pause"}}]}
        return {"result": []}

    assert telegram.once(store, "k", "hello", NOW, say=lambda s: None, api=api)
    assert not telegram.once(store, "k", "hello", NOW, say=lambda s: None, api=api)
    assert len(sent) == 1 and "30 Dec 08:15" in sent[0][1]["text"]
    telegram.commands(say=lambda s: None, api=api)
    assert not control.paused()           # a stranger's /pause is ignored


def test_online_kill_switch_applies_only_when_changed_online():
    env.ENV.write_text("SUPABASE_URL=https://x.supabase.co\nSUPABASE_SECRET_KEY=sb_secret_test\n")
    row = {"kill_switch": True, "updated_at": "t1"}
    cloud.pull_pause(request=lambda *a, **k: [row])
    assert control.paused()
    control.set_paused(False)             # resumed on the computer
    cloud.pull_pause(request=lambda *a, **k: [row])
    assert not control.paused()


def test_cloud_requests_keep_the_key_in_the_header():
    env.ENV.write_text("SUPABASE_URL=https://x.supabase.co/\nSUPABASE_SECRET_KEY=sb_secret_test\n")
    seen = []

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b""

    def opener(request, timeout):
        seen.append(request)
        return Reply()

    cloud.push({"today": {}}, "2027-01-01T06:00:00+05:30", request=partial(cloud.call, opener=opener), say=lambda s: None)
    assert seen[0].full_url.startswith("https://x.supabase.co/rest/v1/documents")
    assert seen[0].get_header("Apikey") == "sb_secret_test" and "secret" not in seen[0].full_url
    assert seen[1].get_method() == "DELETE" and "%2B05:30" in seen[1].full_url


def market(store):
    prices(store, "NIFTY 50", 0.5, volume=0)
    prices(store, "INDIA VIX", 0.0, start=15)
    prices(store, "UP", 3.0, last_volume=5_000_000)
    prices(store, "FLAT", 0.0)
    prices(store, "DOWN", -1.0)
    store.put("pools", [{"pool": p, "symbol": s, "rank": i, "median_value": 1e9, "as_of": NOW.date()}
                        for p in ("swing", "long_term") for i, s in enumerate(("UP", "FLAT", "DOWN"))])


def test_publish_builds_every_screen_and_backup_keeps_records(tmp_path):
    store = Store()
    market(store)
    loaded = dict(CONFIG, rules=dict(CONFIG["rules"], signals=dict(CONFIG["rules"]["signals"],
                  max_missing_weight_pct=100, min_total_score=0)))
    broker.run(store, loaded, NOW, say=lambda s: None)
    built = documents.build(store, loaded, NOW, tmp_path, say=lambda s: None)
    json.dumps(built, allow_nan=False)
    assert {"today", "ideas", "portfolio", "performance", "macro", "health", "settings", "stock_UP"} <= set(built)
    page = built["stock_UP"]
    assert page["plan"]["stop"] < page["facts"]["close"] < page["plan"]["target"]
    assert page["paths"] and page["qty"] > 0 and len(page["bars"]) == documents.BARS_SHOWN
    documents.write(built, tmp_path / "publish")
    assert (tmp_path / "publish" / "stock_UP.json").is_file()
    target = jobs.backup(store, tmp_path, NOW, say=lambda s: None)
    names = zipfile.ZipFile(target).namelist()
    assert "paper_orders.csv" in names and "config/rules.yaml" in names and "candles_day.csv" not in names


def test_local_server_is_private(tmp_path):
    (tmp_path / "publish").mkdir()
    (tmp_path / "publish" / "today.json").write_text('{"ok": 1}')
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(server.Handler, data=tmp_path, directory=str(tmp_path / "publish")))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"

    def get(path, data=None, headers={}):
        request = urllib.request.Request(base + path, data=data, headers=headers)
        with urllib.request.urlopen(request) as reply:
            return json.load(reply)

    try:
        assert get("/api/doc/today") == {"ok": 1}
        note = json.dumps({"symbol": "UP", "decision": "skip", "note": "too high"}).encode()
        get("/api/journal", note, {"Content-Type": "application/json"})
        assert get("/api/journal")[0]["note"] == "too high"
        for path, data, headers in (("/api/doc/..%2F..%2Fsecret", None, {}), ("/api/doc/today", None, {"Host": "evil.example"}),
                                    ("/api/paused", b'{"paused": true}', {"Content-Type": "text/plain"})):
            with pytest.raises(urllib.error.HTTPError):
                get(path, data, headers)
    finally:
        httpd.shutdown()


def test_notifications_reach_registered_phones_and_forget_gone_ones(tmp_path):
    env.ENV.write_text("SUPABASE_URL=https://x.supabase.co\nSUPABASE_SECRET_KEY=sb_secret_test\n")
    calls, got = [], []

    def request(method, path, *args):
        calls.append((method, path))
        return [{"endpoint": "https://push.example/a", "p256dh": "k", "auth": "a"},
                {"endpoint": "https://push.example/b", "p256dh": "k", "auth": "a"}] if method == "GET" else None

    def post(phone, payload):
        got.append(json.loads(payload))
        return 201 if phone["endpoint"].endswith("a") else 410

    assert push.send("hello", "stock/UP", say=lambda s: None, request=request, post=post)
    assert got[0]["body"] == "hello" and got[0]["url"].endswith("/#stock/UP")
    assert calls[-1] == ("DELETE", "push_subscriptions?endpoint=eq.https%3A%2F%2Fpush.example%2Fb")
    key = push.public_key(tmp_path)
    assert len(key) == 87 and push.public_key(tmp_path) == key


def test_holding_at_its_stop_warns_once():
    from engine.intraday import runner

    store = Store()
    store.put("paper_positions", [{"desk": "mine", "symbol": "A", "stop": 95.0, "target": 120.0}])

    class Client:
        def candles(self, *args):
            return {"data": {"candles": [["2026-12-30T10:00:00+05:30", 96, 96, 94, 94, 10]]}}

    said = []
    for _ in range(2):
        runner.watch_holdings(store, Client(), config.load(), {"A": 1}, NOW, say=said.append)
    assert sum("below your stop" in s for s in said) >= 1


def test_a_chart_asked_for_in_the_app_is_built_and_published(tmp_path):
    from engine import live
    from engine.paper import manual

    store = Store()
    market(store)
    env.ENV.write_text("")
    manual.add(store, [{"id": "c", "symbol": "UP", "side": "chart", "created_at": NOW.isoformat()}])
    said = []
    live.chart_pages(store, CONFIG, tmp_path, NOW, say=said.append)
    page = json.loads((tmp_path / "publish" / "stock_UP.json").read_text())
    assert page["bars"] and page["plan"]["stop"] < page["plan"]["target"] and not said
    assert store.query("select status from paper_requests") == [("done",)]


def test_an_opened_stock_gets_todays_candles(tmp_path, monkeypatch):
    from datetime import datetime

    from engine import live
    from engine.ingest.candles import IST

    store, sent = Store(), {}
    now = datetime(2026, 12, 31, 11, 0, tzinfo=IST)
    live.manual.add(store, [{"id": "c1", "symbol": "ABC", "side": "chart", "created_at": now.isoformat()}])
    monkeypatch.setitem(live._TOKENS, now.date(), {"ABC": 1})
    monkeypatch.setattr(live, "publish", lambda data, folder, request=None, name="": sent.update({name: data}))

    class Client:
        def candles(self, token, interval, start, end):
            return [[f"2026-12-31T09:{15 + i}:00+05:30", 10, 11, 9, 10.5, 100] for i in range(12)]

    live.today_pages(store, Client(), config.load(), tmp_path, now)
    assert len(sent["today_ABC"]["bars5"]) == 3 and sent["today_ABC"]["shapes"] == []


def test_industry_list_carries_the_figures_to_compare():
    from datetime import date, timedelta

    from engine.ingest.store import utc

    store = Store()
    seen = utc(NOW)
    store.put("sectors", [{"symbol": "A", "sector": "Healthcare", "source": "t", "published_at": seen}])
    store.put("industries", [{"symbol": "A", "industry": "Drug Manufacturers", "source": "t", "published_at": seen}])
    store.put("candles_day", [{"symbol": "A", "date": NOW.date() - timedelta(days=30 - i), "open": 100 + i, "high": 101 + i,
                               "low": 99 + i, "close": 100 + i, "volume": 1_000_000, "source": "t", "published_at": seen}
                              for i in range(30)])
    got = documents.industry_list(store, seen, {"A": 71.0})["A"]
    assert got["industry"] == "Drug Manufacturers" and got["score"] == 71.0 and got["y1"] is None
    assert got["d1"] == pytest.approx(100 * (129 / 128 - 1)) and got["traded_cr"] > 10


def test_pages_opened_in_the_app_are_kept_and_built_here(tmp_path, monkeypatch):
    store, now = Store(), datetime(2027, 1, 1, 16, 0, tzinfo=IST)
    store.put("paper_requests", [{"id": s, "symbol": s, "side": side, "status": "done", "created_at": utc(now - timedelta(days=ago))}
                                 for s, side, ago in (("NEW", "chart", 0), ("LAST", "chart", 3), ("OLD", "chart", 30), ("BUY", "buy", 1))])
    assert documents.opened_lately(store, utc(now)) == ["NEW", "LAST"]

    built = []
    monkeypatch.setattr(server, "build_page", lambda data, symbol: built.append(symbol))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(server.Handler, data=tmp_path, directory=str(tmp_path)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    ask = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}/api/orders", data=b'{"symbol": "INFY", "side": "chart"}',
                                 headers={"Content-Type": "application/json"})
    assert urllib.request.urlopen(ask).status == 200
    httpd.shutdown()
    httpd.server_close()                      # waits for the request to finish
    assert built == ["INFY"]
