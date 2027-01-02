"""What the tracked news means for one stock: points for the verdict, whether to hold off buying, whether to sell.

Only what was seen by the moment asked about is used. Headline words are a rough reading: a sale needs a
story the morning run opened and rated. Nothing here is tested on past prices. Rules are in config/news.yaml.
"""

from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import yaml

from engine.ingest.store import Store
from engine.news import watch      # by module: watch may still be loading when this is read

SETTINGS = Path(__file__).resolve().parents[2] / "config" / "news.yaml"


@lru_cache
def settings() -> dict:
    return yaml.safe_load(SETTINGS.read_text(encoding="utf-8"))


def kinds(title: str) -> list[str]:
    """Which events of config/news.yaml a headline reads as."""
    return [name for name, e in settings()["events"].items()
            if (watch.matched(title, e.get("also", []))
                or watch.matched(title, e["about"]) and (not e.get("with") or watch.matched(title, e["with"])))
            and not watch.matched(title, e.get("unless", []))]


def touches(title: str) -> str:
    """In words: who a market headline counts for or against."""
    out = []
    for name in kinds(title):
        e = settings()["events"][name]
        parts = [f"for {', '.join(e['helps'])}"] if e.get("helps") else []
        parts += [f"against {', '.join(e['hurts'])}"] if e.get("hurts") else []
        parts += ["against every stock"] if e.get("market") else []
        out.append(f"{name}: {'; '.join(parts)}")
    return ". ".join(out)


class Reader:
    """News as known at `cutoff` (UTC, as stored)."""

    def __init__(self, store: Store, cutoff: datetime):
        c = self.rules = settings()
        self.cutoff = cutoff
        short, long = cutoff - timedelta(days=c["headline_days"]), cutoff - timedelta(days=c["company_days"])
        self.industry = dict(store.query("select symbol, arg_max(industry, published_at) from industries "
                                         "where published_at <= ? group by symbol", cutoff))
        self.industry |= c.get("industry_is", {})
        self.rated, self.heard = {}, {}
        for symbol, title, tone, importance, at in store.query(
                "select symbol, title, tone, importance, published_at from news_items "
                "where published_at >= ? and published_at <= ? order by published_at desc", long, cutoff):
            self.rated.setdefault(symbol, []).append((title, tone, importance, at))
        for symbol, title in store.query("select symbol, title from watch_items where seen_at >= ? and seen_at <= ? "
                                         "and published_at >= ? order by published_at desc", short, cutoff, short):
            self.heard.setdefault(symbol, []).append(title)
        self.events = self._events(short)

    def _events(self, since: datetime) -> dict:
        """{event: a headline} for the events seen often enough, opposite ways cancelling."""
        titles = self.heard.get(watch.MARKET, []) + [t for t, _, _, at in self.rated.get(watch.MARKET, []) if at >= since]
        seen = {}
        for title in titles:
            for name in kinds(title):
                seen.setdefault(name, []).append(title)
        events, out = self.rules["events"], {}
        for name, found in seen.items():
            opposite = name.replace(" up", " down") if name.endswith(" up") else name.replace(" down", " up")
            opposite = {"rupee weaker": "rupee stronger", "rupee stronger": "rupee weaker"}.get(name, opposite)
            lead = len(found) - (len(seen.get(opposite, [])) if opposite != name else 0)
            if lead >= events[name].get("needs", 1):
                out[name] = found[0]
        return out

    def company(self, symbol: str) -> tuple[int, str]:
        rated = self.rated.get(symbol, [])
        total = sum(tone * importance for _, tone, importance, _ in rated)
        if total:
            points = (2 if abs(total) >= 4 else 1) * (1 if total > 0 else -1)
            title = next(t for t, tone, _, _ in rated if tone * total > 0)
            return points, f"Company news is {'good' if total > 0 else 'bad'}: {title}"
        for words, points, word in ((self.rules["bad_words"], -1, "bad"), (self.rules["good_words"], 1, "good")):
            for title in self.heard.get(symbol, []):
                if watch.matched(title, words):
                    return points, f"A headline that reads {word} (unchecked): {title}"
        return 0, ""

    def stock(self, symbol: str) -> dict:
        """{"points": -2..2, "reasons": [(points, words)]}. Each event counts once however many headlines it has."""
        reasons, industry = [], self.industry.get(symbol)
        own, why = self.company(symbol)
        if own:
            reasons.append((own, why))
        sector, market = [], None
        for name, title in self.events.items():
            e = self.rules["events"][name]
            sign = 1 if industry in e.get("helps", []) else -1 if industry in e.get("hurts", []) else 0
            if sign:
                sector.append((sign, f"{name.capitalize()} {'helps' if sign > 0 else 'hurts'} {industry}: {title}"))
            if e.get("market") and not market:
                market = (e["market"], f"{name.capitalize()} weighs on the whole market: {title}")
        net = sum(s for s, _ in sector)
        if net:                       # industries count one point at most, whichever way more events lean
            reasons.append(next((s, w) for s, w in sector if s * net > 0))
        if market and net <= 0:       # what an event helps is not marked down with the rest of the market
            reasons.append(market)
        return {"points": max(-2, min(2, sum(p for p, _ in reasons))), "reasons": reasons}

    def tag(self, symbol: str) -> dict:
        """The points and why, for an idea card."""
        found = self.stock(symbol)
        return {"points": found["points"], "reasons": [words for _, words in found["reasons"]]}

    def blocks(self, symbol: str) -> str | None:
        """Why not to buy it now, if the news says so."""
        found = self.stock(symbol)
        if found["points"] > self.rules["block_buys_at_most"]:
            return None
        return "news against it: " + "; ".join(w for p, w in found["reasons"] if p < 0)

    def sell(self, symbol: str) -> str | None:
        """Why to sell a holding, only for a rated, very bad and recent story about the company."""
        c = self.rules["sell_on"]
        for title, tone, importance, at in self.rated.get(symbol, []):
            if tone <= c["tone"] and importance >= c["importance"] and self.cutoff - at <= timedelta(days=c["days"]):
                return f"bad news: {title}"
        return None

    def sales(self, held, orders: list[dict]) -> list[dict]:
        """Sell orders for holdings with bad news that are not being sold already."""
        going = {o["symbol"] for o in orders if o["side"] == "sell"}
        return [{"symbol": s, "side": "sell", "why": why, "signal_day": None} for s in held
                if s not in going and (why := self.sell(s))]
