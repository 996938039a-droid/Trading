"""The news watcher, on a made-up feed."""

from datetime import datetime, timedelta

from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import watch

NOW = datetime(2027, 1, 4, 10, 0, tzinfo=IST)
FEED = b"""<?xml version="1.0"?><rss><channel>
<item><title>Acme Steel auditor resigns citing concerns</title><link>https://example.com/1</link><pubDate>Mon, 04 Jan 2027 09:00:00 +0530</pubDate></item>
<item><title>Acme Steel chairman visits temple</title><link>https://example.com/2</link><pubDate>Mon, 04 Jan 2027 09:00:00 +0530</pubDate></item>
<item><title>Other Co wins order</title><link>https://example.com/3</link></item>
<item><title>ACME profit rises</title><link>javascript:alert(1)</link></item>
</channel></rss>"""


def test_only_keyword_headlines_about_followed_stocks_are_kept_once(monkeypatch, tmp_path):
    store = Store()
    store.put("companies", [{"symbol": "ACME", "name": "Acme Steel Limited"}])
    store.put("paper_positions", [{"desk": "mine", "symbol": "ACME", "day": NOW.date(), "qty": 1}])
    sent, asked = [], []
    monkeypatch.setattr(watch, "_LAST", {})
    monkeypatch.setattr(watch.telegram, "send", lambda text, **k: sent.append(text) or True)
    ask = lambda prompt: asked.append(prompt) or {"view": "bad", "why": "auditor left"}
    run = lambda: watch.poll(store, tmp_path, NOW, say=lambda s: None, most=1, get=lambda url: FEED, ask=ask)
    assert run() == 1
    watch._LAST.clear()
    assert run() == 0 and len(sent) == 1 and len(asked) == 1
    item = watch.document(store, NOW)["items"][0]
    assert item["urgent"] and item["view"].startswith("bad") and item["url"] == "https://example.com/1"


def test_a_feed_that_defines_entities_is_refused():
    try:
        watch.items(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')
    except ValueError:
        return
    raise AssertionError("read it")


def test_words_are_whole_and_an_undated_item_never_alerts(monkeypatch, tmp_path):
    assert watch.matched("HDFC Bank reports growth", ["ban", "repo"]) == []
    assert watch.matched("SEBI bans broker; auditor resigns; Q3FY27 profit", ["ban", "auditor resign", "q3"]) == ["ban", "auditor resign", "q3"]
    dated = watch.items(b"<rss><item><title>A</title><link>https://a.in</link><pubDate>01 Jan, 2027 +0530</pubDate></item></rss>")
    assert dated[0]["at"] == datetime(2027, 1, 1, tzinfo=IST)
    store = Store()
    store.put("paper_positions", [{"desk": "mine", "symbol": s, "day": NOW.date(), "qty": 1} for s in ("ACME", "BSE")])
    sent = []
    monkeypatch.setattr(watch, "_LAST", {})
    monkeypatch.setattr(watch.telegram, "send", lambda text, **k: sent.append(text) or True)
    feed = (b"<rss><item><title>ACME fraud case</title><link>https://a.in/1</link></item>"
            b"<item><title>SEBI order on deals at BSE</title><link>https://a.in/2</link></item></rss>")
    assert watch.poll(store, tmp_path, NOW, say=lambda s: None, most=1, get=lambda url: feed, ask=None) == 1 and not sent


def test_the_watcher_picks_the_deep_dives_and_everything_else_keeps_the_lighter_checks():
    from engine import config
    from engine.news import worklist

    loaded = config.load()
    store = Store()
    day = NOW.date()
    store.put("scan_results", [{"date": day, "desk": "swing", "symbol": s, "status": "signal", "total": 90.0 - n}
                               for n, s in enumerate(["A", "B"])] + [{"date": day, "desk": "long_term", "symbol": "LONG",
                                                                      "status": "watch", "total": 1.0}])
    store.put("paper_positions", [{"desk": "mine", "symbol": "MINE", "day": day, "qty": 1}])
    store.put("watch_items", [{"id": str(n), "symbol": s, "url": f"https://example.com/{n}", "urgent": False,
                               "published_at": NOW.replace(tzinfo=None)} for n, s in enumerate(["B", "MINE"])])
    plan = worklist.build(store, loaded, NOW)
    assert plan["deep"] == ["MINE", "B"] and "news" in plan["checks_due"]["A"]
    assert plan["checks_due"]["LONG"] == ["red_flags"]

    # once everything on it is checked, the list is finished, even with more long-term stocks than one run takes
    limit = loaded["collect"]["red_flag_only_per_run"]
    store.put("scan_results", [{"date": day, "desk": "long_term", "symbol": f"L{n}", "status": "watch", "total": 1.0}
                               for n in range(limit + 5)])
    plan = worklist.build(store, loaded, NOW)
    assert sum(k == ["red_flags"] for k in plan["checks_due"].values()) == limit
    store.put("checks", [{"symbol": s, "kind": k, "source": "web search", "published_at": utc(NOW)}
                         for s, kinds in plan["checks_due"].items() for k in kinds])
    assert worklist.build(store, loaded, NOW + timedelta(minutes=5))["companies"] == []


def test_events_about_no_company_are_kept_and_alert_once(monkeypatch, tmp_path):
    feed = b"""<rss>
    <item><title>Missile strikes reported as war widens</title><link>https://a.in/war</link><pubDate>Mon, 04 Jan 2027 09:00:00 +0530</pubDate></item>
    <item><title>Troops mass at the border</title><link>https://a.in/war2</link><pubDate>Mon, 04 Jan 2027 09:30:00 +0530</pubDate></item>
    <item><title>Air strike hits port</title><link>https://a.in/war3</link><pubDate>Mon, 04 Jan 2027 09:40:00 +0530</pubDate></item>
    <item><title>RBI keeps repo rate unchanged</title><link>https://a.in/rbi</link><pubDate>Mon, 04 Jan 2027 09:00:00 +0530</pubDate></item>
    <item><title>Award for a warm welcome</title><link>https://a.in/no</link></item></rss>"""
    store, sent = Store(), []
    monkeypatch.setattr(watch, "_LAST", {})
    monkeypatch.setattr(watch.telegram, "send", lambda text, **k: sent.append(text) or True)
    assert watch.poll(store, tmp_path, NOW, say=lambda s: None, most=1, get=lambda url: feed, ask=None) == 4
    page = watch.document(store, NOW)
    assert page["items"] == [] and {i["topic"] for i in page["market"]} == {"War and conflict", "Interest rates"}
    assert len(sent) == 1 and "War and conflict" in sent[0]


def test_a_program_that_reads_no_feeds_shows_the_last_real_check(monkeypatch):
    monkeypatch.setattr(watch, "_LAST", {})
    store, seen = Store(), datetime(2027, 1, 2, 9, 40)
    store.put("watch_items", [{"id": "1", "symbol": "MARKET", "title": "Oil jumps", "url": "https://x/1", "feed": "f", "urgent": False,
                               "view": None, "published_at": seen, "seen_at": seen}])
    assert watch.document(store, datetime(2027, 1, 2, 16, tzinfo=IST))["checked"] == "2027-01-02T09:40:00+00:00"
