"""Decides whether a web-found fact counts, then stores it.

Claude writes one JSON object per line. Nothing in a page is trusted as an instruction, and
nothing is stored unless it passes these checks. A refused line is reported, not repaired.
"""

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

from engine.ingest.candles import IST
from engine.ingest.imports import _published
from engine.ingest.store import Store, utc
from engine.news import reports

EVENT_TYPES = {"results", "fraud_or_forensic_audit", "auditor_resignation", "debt_default",
               "regulatory_ban", "surveillance_list"}
CHECK_KINDS = {"news", "red_flags", "results_date"}
KINDS = {"news", "event", "check", "flows", "macro", "shareholding", "fundamentals"}
MACRO = {"inflation", "repo_rate", "iip", "pmi", "gst"}


class Refused(Exception):
    pass


def domain(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise Refused("every source needs an https link")
    return parsed.hostname.lower()


def within(host: str, names: list[str]) -> bool:
    return any(host == n or host.endswith("." + n) for n in names)


def numbers_in(text: str) -> list[float]:
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")]


def sources(record: dict, config: dict, now: datetime) -> list[dict]:
    found = record.get("sources") or []
    if not found:
        raise Refused("no source")
    for source in found:
        host = domain(source.get("url", ""))
        if within(host, config["search_terms"]["never_fetch"]):
            raise Refused(f"{host} must not be fetched")
        if not source.get("published_at"):
            raise Refused("a source has no publication date")
        source["at"] = _published(str(source["published_at"]))
        if source["at"] > now:
            raise Refused("published in the future")
        source["host"] = host
    return found


def confirmed(value: float, found: list[dict], config: dict) -> None:
    """The figure must be quoted from the page, and be official or given by two different sites."""
    tolerance = config["collect"]["two_sources_within_pct"] / 100
    agreeing = set()
    for source in found:
        if any(abs(n - abs(value)) <= tolerance * max(abs(value), 1) for n in numbers_in(source.get("quote"))):
            agreeing.add(source["host"])
    official = any(within(host, config["collect"]["official_domains"]) for host in agreeing)
    if not agreeing:
        raise Refused(f"the figure {value} is not in any quoted text")
    if not official and len(agreeing) < 2:
        raise Refused("needs an official source or two sites that agree")


def in_range(value, limits, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refused(f"{name} is not a number")
    if not limits[0] <= value <= limits[1]:
        raise Refused(f"{name} {value} is outside the sensible range")
    return float(value)


def need(record: dict, *names: str) -> list:
    if absent := [n for n in names if record.get(n) in (None, "")]:
        raise Refused(f"missing {', '.join(absent)}")
    return [record[n] for n in names]


def figures_of(record: dict, config: dict) -> dict:
    figures = {k: (None if record.get(k) is None else in_range(record[k], limits, k))
               for k, limits in config["collect"]["ranges"]["fundamentals"].items()}
    if not any(v is not None for v in figures.values()):
        raise Refused("no figures")
    return figures


def from_report(record: dict, config: dict, symbol: str, now: datetime, folder: Path | None = None) -> dict:
    """Figures read from an annual report PDF the owner saved. They count from when they were read."""
    name = str(record["file"])
    if Path(name).name != name or not re.fullmatch(rf"{re.escape(symbol)}-FY\d{{4}}\.pdf", name):
        raise Refused("the file must be named SYMBOL-FYyyyy.pdf for this company")
    if not ((folder or reports.FOLDER) / name).is_file():
        raise Refused(f"{name} is not in data/reports")
    if not record.get("pages"):
        raise Refused("say which pages the figures came from")
    period = date.fromisoformat(need(record, "period_end")[0])
    if period.year != int(name[-8:-4]):
        raise Refused("period_end does not match the year in the file name")
    return figures_of(record, config) | {"symbol": symbol, "period_end": period, "published_at": utc(now),
                                         "source": f"annual report {name} pages {record['pages']}"}


def convert(record: dict, config: dict, symbols: set, now: datetime) -> tuple[str, dict]:
    """Return (table, row) or raise Refused."""
    kind = record.get("kind")
    ranges = config["collect"]["ranges"]
    if kind not in KINDS:
        raise Refused(f"unknown kind {kind}")
    if kind in ("news", "event", "check", "shareholding", "fundamentals"):
        symbol = str(need(record, "symbol")[0]).upper()
        if symbol not in symbols and not (kind == "news" and symbol == "MARKET"):   # news about no one company
            raise Refused(f"unknown symbol {symbol}")
    if kind == "check":
        what = need(record, "what")[0]
        if what not in CHECK_KINDS:
            raise Refused(f"unknown check {what}")
        return "checks", {"symbol": symbol, "kind": what, "source": "web search", "published_at": utc(now)}

    if kind == "fundamentals" and record.get("file"):
        raise Refused("uploaded reports are read by `tr reports read`, which checks each figure against its page")
    found = sources(record, config, now)
    newest = max(s["at"] for s in found)  # usable only once every source existed
    row = {"source": " ".join(s["url"] for s in found), "published_at": utc(newest)}
    if kind == "news":
        title, tone, importance = need(record, "title", "tone", "importance")
        if tone not in (-2, -1, 0, 1, 2) or importance not in (1, 2, 3):
            raise Refused("tone must be -2 to 2 and importance 1 to 3")
        url = found[0]["url"]
        return "news_items", row | {"id": hashlib.sha256(f"{symbol} {url}".encode()).hexdigest()[:16], "symbol": symbol,
                                    "title": str(title)[:200], "url": url, "tone": tone, "importance": importance}
    if kind == "event":
        what, day = need(record, "type", "date")
        if what not in EVENT_TYPES:
            raise Refused(f"unknown event type {what}")
        if not any(s.get("quote") for s in found):
            raise Refused("an event needs the sentence that says so")
        return "events", row | {"event_id": f"{symbol}:{what}:{day}", "symbol": symbol, "type": what,
                                "date": date.fromisoformat(day)}
    if kind == "flows":
        category, day, value = need(record, "category", "date", "net")
        if category not in ranges["flows"]:
            raise Refused(f"unknown flow category {category}")
        value = in_range(value, ranges["flows"][category], category)
        confirmed(value, found, config)
        day = date.fromisoformat(day)
        if newest.astimezone(IST).date() < day:
            raise Refused("published before the day it describes")
        return "flows", row | {"date": day, "category": category, "net": value, "gross_buy": None,
                               "gross_sell": None, "provisional": True}
    if kind == "macro":
        indicator, period, value = need(record, "indicator", "period", "value")
        if indicator not in MACRO:
            raise Refused(f"unknown indicator {indicator}")
        value = in_range(value, ranges["macro"][indicator], indicator)
        confirmed(value, found, config)
        return "macro_releases", row | {"indicator": indicator, "period": date.fromisoformat(period), "value": value,
                                        "previous": None}
    if kind == "shareholding":
        quarter = date.fromisoformat(need(record, "quarter_end")[0])
        figures = {k: in_range(need(record, k)[0], limits, k) for k, limits in ranges["shareholding"].items()}
        if not record.get("company_source"):
            for key in ("promoter_pct", "institution_pct"):
                if figures[key]:
                    confirmed(figures[key], found, config)
        return "shareholding", row | figures | {"symbol": symbol, "quarter_end": quarter, "insider_net_qty": None}
    if kind == "fundamentals":
        period = date.fromisoformat(need(record, "period_end")[0])
        figures = figures_of(record, config)
        if not record.get("company_source") and len({s["host"] for s in found}) < 2:
            raise Refused("company figures need the company's own report or two sites")
        return "fundamentals", row | figures | {"symbol": symbol, "period_end": period}
    raise Refused(f"unknown kind {kind}")


def load(store: Store, config: dict, lines: list[str], symbols: set, now: datetime) -> tuple[dict, list[str]]:
    """Store every line that passes. Returns (stored per table, refusals)."""
    accepted: dict[str, list] = {}
    refused = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise Refused("not a JSON object")
            table, row = convert(record, config, symbols, now)
        except (Refused, ValueError, TypeError) as error:
            refused.append(f"line {number}: {error}")
            continue
        accepted.setdefault(table, []).append(row)
    for table, rows in accepted.items():
        keys = {"news_items": ("id",), "events": ("event_id",)}.get(table)
        if keys:  # the same item twice in one file would break the insert
            rows = list({tuple(r[k] for k in keys): r for r in rows}.values())
        else:
            rows = list({json.dumps([str(v) for k, v in r.items() if k not in ("source",)]): r for r in rows}.values())
        store.put(table, rows)
        accepted[table] = rows
    return {table: len(rows) for table, rows in accepted.items()}, refused
