import subprocess
import sys
from datetime import datetime, timedelta

from engine.ingest.store import Store
from engine.intraday.runner import with_news
from engine.news import impact

NOW = datetime(2027, 1, 4, 3, 45)


def store_with(headlines=(), rated=()):
    store = Store()
    store.put("industries", [{"symbol": s, "industry": i, "source": "test", "published_at": NOW - timedelta(days=30)}
                             for s, i in (("AIR", "Airlines"), ("OIL", "Oil & Gas E&P"), ("SOFT", "Software - Application"))])
    store.put("watch_items", [{"id": str(n), "symbol": s, "title": t, "url": f"https://x/{n}", "feed": "f", "urgent": False,
                               "view": None, "published_at": NOW - timedelta(hours=2), "seen_at": NOW - timedelta(hours=1)}
                              for n, (s, t) in enumerate(headlines)])
    store.put("news_items", [{"id": f"r{n}", "symbol": s, "title": t, "url": f"https://y/{n}", "tone": tone, "importance": imp,
                              "source": "web", "published_at": NOW - timedelta(days=1)}
                             for n, (s, t, tone, imp) in enumerate(rated)])
    return store


def test_an_oil_rise_counts_by_industry():
    news = impact.Reader(store_with([("MARKET", "Crude oil prices surge as supply is disrupted")]), NOW)
    assert news.stock("AIR")["points"] == -1
    assert news.stock("OIL")["points"] == 1
    assert news.stock("SOFT")["points"] == 0


def test_war_needs_several_headlines_and_then_counts_for_every_stock():
    one = [("MARKET", "Missile strikes launched overnight")]
    assert impact.Reader(store_with(one), NOW).stock("SOFT")["points"] == 0
    three = one + [("MARKET", "War escalates as troops attack"), ("MARKET", "Air strike kills dozens")]
    news = impact.Reader(store_with(three), NOW)
    assert news.stock("SOFT")["points"] == -1
    assert news.blocks("AIR") and not news.blocks("SOFT")


def test_only_a_rated_very_bad_story_sells():
    news = impact.Reader(store_with([("SOFT", "SOFT faces fraud probe")]), NOW)
    assert news.stock("SOFT")["points"] == -1 and news.sell("SOFT") is None
    news = impact.Reader(store_with(rated=[("SOFT", "Auditor finds books falsified", -2, 3)]), NOW)
    assert news.stock("SOFT")["points"] == -2 and news.blocks("SOFT") and news.sell("SOFT")
    assert news.sales({"SOFT": {}}, [])[0]["side"] == "sell"


def test_nothing_seen_later_is_used():
    store = store_with(rated=[("SOFT", "Auditor finds books falsified", -2, 3)])
    assert impact.Reader(store, NOW - timedelta(days=3)).stock("SOFT")["points"] == 0


def test_headlines_that_only_look_like_an_event_are_left_out():
    for title in ("Cheaper RBI forex swaps help India Inc raise $33.9 bn", "US Fed raises interest rate by 25 basis points",
                  "How cable makers could face margin pressure as a copper tariff sends prices soaring"):
        assert impact.kinds(title) == []
    assert impact.kinds("Rupee slips 10 paise as crude jumps") == ["rupee weaker"]   # oil is unclear: "slips" and "jumps"
    assert impact.kinds("RBI cuts repo rate by 25 basis points") == ["interest rates down"]
    assert impact.kinds("RBI raises repo rate to 6%") == ["interest rates up"]


def test_each_news_module_can_be_imported_on_its_own():
    for module in ("engine.news.impact", "engine.news.watch", "engine.screeners.market"):
        done = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr


def test_war_and_oil_threats_are_read_without_an_action_word():
    for title in ("Iran war: Indian Embassy opens Qatar helpline", "Photos: Aftermath of US-Israeli strikes on Iran",
                  "West Asia tensions keep traders on edge"):
        assert impact.kinds(title) == ["war escalation"]
    assert "oil supply cut off" in impact.kinds("Iran sets deadline for Gulf oil terminals, puts supplies at risk")
    assert impact.kinds("Iran war: ceasefire talks begin") == []
    assert impact.kinds("Trump says easier to defeat Iran than do a deal") == []


def test_what_war_or_oil_helps_is_lifted():
    war = [("MARKET", "Missile strikes launched overnight"), ("MARKET", "War escalates as troops attack"),
           ("MARKET", "Air strike kills dozens"), ("MARKET", "Crude oil prices surge as supply is disrupted")]
    news = impact.Reader(store_with(war), NOW)
    assert news.stock("OIL")["points"] == 1
    assert news.stock("SOFT")["points"] == -1


def test_intraday_ideas_carry_the_news_and_put_good_news_higher():
    news = impact.Reader(store_with([("MARKET", "Crude oil prices surge as supply is disrupted")]), NOW)
    found = with_news({"ideas": [{"symbol": "SOFT", "state": "waiting"}, {"symbol": "OIL", "state": "waiting"},
                                 {"symbol": "AIR", "state": "above the range"}]}, news)
    assert [i["symbol"] for i in found["ideas"]] == ["AIR", "OIL", "SOFT"]
    assert found["ideas"][1]["news"]["points"] == 1


def test_a_cut_in_oil_supply_counts_without_the_word_price():
    for title in ("US suspends Hormuz transit support", "Iran Guards ban tankers from Gulf oil terminals"):
        assert impact.kinds(title) == ["oil supply cut off"]
