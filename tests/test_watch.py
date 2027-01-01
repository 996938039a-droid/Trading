"""The news watcher, on a made-up feed."""

from datetime import datetime

from engine.ingest.candles import IST
from engine.ingest.store import Store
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
