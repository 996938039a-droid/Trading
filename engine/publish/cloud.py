"""Sends the screen documents to the owner's Supabase project and reads back the kill switch and journal.

The secret key stays in .env on this computer. It is never printed or put in web code.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine import control, env
from engine.news import reports
from engine.paper import manual


class CloudError(OSError):
    pass


def settings() -> tuple[str, str] | None:
    url, key = env.get("SUPABASE_URL"), env.get("SUPABASE_SECRET_KEY")
    return (url.rstrip("/"), key) if url and key else None


def call(method: str, path: str, body=None, prefer: str = "", opener=urllib.request.urlopen):
    found = settings()
    if not found:
        raise CloudError("no Supabase settings in .env")
    url, key = found
    if not url.startswith("https://"):
        raise CloudError("SUPABASE_URL must start with https://")
    headers = {"apikey": key, "Content-Type": "application/json", "User-Agent": "trading-research"}
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    if prefer:
        headers["Prefer"] = prefer
    request = urllib.request.Request(f"{url}/rest/v1/{path}", method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
    try:
        with opener(request, timeout=30) as reply:
            text = reply.read()
    except urllib.error.HTTPError as error:
        raise CloudError(f"Supabase refused the request ({error.code})") from None
    except (urllib.error.URLError, TimeoutError):
        raise CloudError("could not reach Supabase") from None
    return json.loads(text) if text else None


def push(documents: dict, stamp: str, request=call, say=print) -> None:
    rows = [{"name": name, "data": data, "updated_at": stamp} for name, data in documents.items()]
    for start in range(0, len(rows), 10):
        request("POST", "documents?on_conflict=name", rows[start:start + 10], "resolution=merge-duplicates,return=minimal")
    request("DELETE", f"documents?name=like.stock_*&updated_at=lt.{stamp.replace('+', '%2B')}")
    say(f"Published {len(rows)} documents to the online dashboard")


def download(name: str, opener=urllib.request.urlopen) -> bytes:
    url, key = settings()
    headers = {"apikey": key, "User-Agent": "trading-research"}
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(f"{url}/storage/v1/object/reports/{urllib.parse.quote(name)}", headers=headers)
    try:
        with opener(request, timeout=120) as reply:
            return reply.read()
    except (urllib.error.URLError, TimeoutError):
        raise CloudError(f"could not download {name}") from None


def uploaded(opener=urllib.request.urlopen) -> list[dict]:
    """The report files uploaded from the app."""
    url, key = settings()
    headers = {"apikey": key, "Content-Type": "application/json", "User-Agent": "trading-research"}
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(f"{url}/storage/v1/object/list/reports", method="POST", headers=headers,
                                     data=json.dumps({"prefix": "", "limit": 1000}).encode())
    try:
        with opener(request, timeout=30) as reply:
            return json.loads(reply.read())
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise CloudError("could not list the uploaded reports") from None


def pull_orders(store, request=call, say=print) -> None:
    """Fake buys and sells asked for in the online app."""
    if not settings():
        return
    try:
        rows = request("GET", "fake_orders?select=*&order=created_at.desc&limit=500") or []
        if count := manual.add(store, rows):
            say(f"  {count} new fake order(s) from the app")
    except (CloudError, KeyError, ValueError) as error:
        say(f"  could not read fake orders: {error}")


def chart_requests(request=call) -> set:
    """Ids of stock pages asked for in the online app in the last hour."""
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {row["id"] for row in request("GET", f"fake_orders?select=id&side=eq.chart&created_at=gt.{since}") or []}


def pull_reports(folder: Path | None = None, listing=None, fetch=None, say=print) -> None:
    """Save uploaded PDFs that are new or replaced."""
    if not settings():
        return
    folder = folder or reports.FOLDER
    try:
        for item in (listing or uploaded)():
            name, stamp = item.get("name", ""), str(item.get("updated_at", ""))
            if not reports.NAME.fullmatch(name):
                continue
            folder.mkdir(parents=True, exist_ok=True)
            marker = folder / f".{name}.stamp"
            if (folder / name).is_file() and marker.is_file() and marker.read_text(encoding="utf-8") == stamp:
                continue
            data = (fetch or download)(name)
            if not data.startswith(b"%PDF"):
                say(f"  {name} is not a PDF; skipped")
                continue
            (folder / name).write_bytes(data)
            marker.write_text(stamp, encoding="utf-8")
            say(f"  saved the uploaded report {name}")
    except CloudError as error:
        say(f"  {error}")


def quote(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def pull_pause(request=call, say=print) -> None:
    """The kill switch set in the web app counts here too."""
    if not settings():
        return
    try:
        rows = request("GET", "settings?select=kill_switch,updated_at")
        if rows:
            seen = control.STATE.with_name("cloud_switch.txt")
            # only a change made online overrides what was set on this computer or by phone
            if not seen.exists() or seen.read_text(encoding="utf-8") != rows[0]["updated_at"]:
                if seen.exists() or rows[0]["kill_switch"]:
                    control.set_paused(rows[0]["kill_switch"])
                seen.parent.mkdir(parents=True, exist_ok=True)
                seen.write_text(rows[0]["updated_at"], encoding="utf-8")
    except (CloudError, KeyError, ValueError) as error:
        say(f"  could not read the online kill switch: {error}")
