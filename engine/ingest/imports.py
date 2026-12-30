"""Manual CSV import for data with no reliable free feed. All rows load, or none do."""

import csv
import hashlib
from datetime import date, datetime, time
from pathlib import Path

from .candles import IST
from .store import TABLES, Store, utc

KINDS = {"fundamentals": "fundamentals", "flows": "flows", "global": "global_series",
         "macro": "macro_releases", "events": "events",
         "sectors": "sectors", "shareholding": "shareholding", "news": "news_items", "checks": "checks"}
# the date a row describes: it cannot be published before it (events are announced ahead)
PERIOD = {"fundamentals": "period_end", "flows": "date", "global_series": "date", "macro_releases": "period",
          "shareholding": "quarter_end"}
OPTIONAL = {"events": {"symbol"}, "macro_releases": {"previous"},
            "flows": {"gross_buy", "gross_sell"}}


class BadFile(Exception):
    pass


def _published(text: str) -> datetime:
    if len(text) == 10:  # a date only: assume the end of that day, so nothing is used early
        return datetime.combine(date.fromisoformat(text), time(23, 59), IST)
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=IST)


def _value(text: str, kind: str):
    if kind == "double":
        return float(text.replace(",", ""))
    if kind in ("integer", "bigint"):
        return int(text.replace(",", ""))
    if kind == "date":
        return date.fromisoformat(text)
    if kind == "boolean":
        return {"true": True, "yes": True, "false": False, "no": False}[text.lower()]
    return text


def load(store: Store, kind: str, path: Path, now: datetime) -> int:
    table = KINDS[kind]
    columns = dict(part.split() for part in TABLES[table][0].split(","))
    key = {k.strip() for k in TABLES[table][1].split(",")}
    required = {"source", "published_at"} | key
    if table == "flows":
        required |= {"net", "provisional"}
    if table in ("global_series", "macro_releases"):
        required.add("value")
    if table == "events":
        required |= {"type", "date"}
    required |= {"sectors": {"sector"}, "news_items": {"symbol", "title", "url", "tone", "importance"},
                 "shareholding": {"promoter_pct", "institution_pct", "pledge_pct"}}.get(table, set())
    required -= OPTIONAL.get(table, set())
    raw = Path(path).read_bytes()
    reader = csv.DictReader(raw.decode("utf-8-sig").splitlines())
    names = set(reader.fieldnames or [])
    if unknown := names - set(columns):
        raise BadFile(f"unknown columns: {', '.join(sorted(unknown))}")
    if absent := required - names:
        raise BadFile(f"missing columns: {', '.join(sorted(absent))}")
    rows = []
    for line, record in enumerate(reader, 2):
        row = dict.fromkeys(columns)
        for name, text in record.items():
            text = (text or "").strip()
            if not text:
                if name in required:
                    raise BadFile(f"line {line}: {name} is empty")
                continue
            try:
                row[name] = _published(text) if name == "published_at" else _value(text, columns[name])
            except (ValueError, KeyError):
                raise BadFile(f"line {line}: bad {name}: {text}") from None
        if row["published_at"] > now:
            raise BadFile(f"line {line}: published_at is in the future")
        if table in PERIOD and row["published_at"].astimezone(IST).date() < row[PERIOD[table]]:
            raise BadFile(f"line {line}: published_at is before {PERIOD[table]}")
        row["published_at"] = utc(row["published_at"])
        rows.append(row)
    store.put(table, rows)
    digest = hashlib.sha256(raw).hexdigest()
    store.put("raw_files", [{"file_id": digest[:16], "dataset": table, "path": str(path), "sha256": digest,
                             "source": "manual import", "fetched_at": utc(now)}])
    return len(rows)
