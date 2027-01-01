"""Serves the web app on this computer only, with the published documents and a local journal."""

import json
import threading
import uuid
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import duckdb

from engine import chat, control
from engine.ingest.candles import IST
from engine.news import reports
from engine import config
from engine.ingest.store import Store
from engine.publish import documents

ROOT = Path(__file__).resolve().parents[2]
DECISIONS = {"take", "skip", "note"}
MAX_UPLOAD = 50 * 1024 * 1024


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, data: Path, **kwargs):
        self.data = data
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass

    def reply(self, status: int, value) -> None:
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def stream(self, rows) -> None:
        """One JSON object per line, sent as it is written. The answer can take many minutes."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            for row in rows:
                self.wfile.write(json.dumps(row).encode() + b"\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionError):
            rows.close()                                   # the page was closed: stop the model

    def local(self) -> bool:
        return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

    def upload(self, name: str) -> None:
        size = int(self.headers.get("Content-Length", 0))
        if not reports.NAME.fullmatch(name) or not 0 < size <= MAX_UPLOAD:
            return self.reply(400, {"error": "not a report name, or too large"})
        body = self.rfile.read(size)
        if not body.startswith(b"%PDF"):
            return self.reply(400, {"error": "that file is not a PDF"})
        folder = self.data / "reports"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(body)
        return self.reply(200, {"saved": name})

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "local only"})
        path = self.path.split("?")[0]
        if path == "/api/journal":
            return self.reply(200, read_journal(self.data))
        if path == "/api/plans":
            return self.reply(200, read_list(self.data / "my_plans.json"))
        if path == "/api/orders":
            return self.reply(200, read_list(self.data / "fake_orders.json"))
        if path == "/api/reports":
            return self.reply(200, sorted(p.name for p in (self.data / "reports").glob("*.pdf")))
        if path == "/api/paused":
            return self.reply(200, {"paused": control.paused(self.data / "state.json")})
        if path.startswith("/api/doc/"):
            name = path.removeprefix("/api/doc/")
            found = self.data / "publish" / f"{name}.json"
            if not name.replace("_", "").replace("-", "").replace("&", "").isalnum() or not found.is_file():
                return self.reply(404, {"error": "not found"})
            return self.reply(200, json.loads(found.read_text(encoding="utf-8")))
        super().do_GET()

    def do_POST(self):
        # only this app's own pages may change anything
        if self.local() and self.path.startswith("/api/report?name=") and self.headers.get("Content-Type") == "application/pdf":
            return self.upload(unquote(self.path.split("=", 1)[1]))
        if not self.local() or self.headers.get("Content-Type") != "application/json":
            return self.reply(403, {"error": "refused"})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
            if self.path == "/api/chat" and str(body.get("question", "")).strip():
                fresh_page(self.data, str(body.get("symbol", "")).strip().upper())
                return self.stream(chat.answer(self.data, body))
            if self.path == "/api/paused":
                control.set_paused(bool(body["paused"]), self.data / "state.json")
                return self.reply(200, {"paused": bool(body["paused"])})
            if self.path == "/api/orders" and body["side"] in ("buy", "sell", "cancel", "update", "chart"):
                rows = read_list(self.data / "fake_orders.json")
                row = {"id": str(uuid.uuid4()), "symbol": str(body["symbol"]).upper()[:20], "side": body["side"],
                       "qty": int(body["qty"]) if body.get("qty") else None,
                       "stop": float(body["stop"]) if body.get("stop") else None,
                       "target": float(body["target"]) if body.get("target") else None,
                       "created_at": datetime.now(IST).isoformat()}   # set here, so it cannot be backdated
                if body.get("term") in ("intraday", "swing", "long"):
                    row |= {"term": body["term"]}
                if body.get("entry") and body.get("trigger_when") in ("above", "below"):
                    row |= {"entry": float(body["entry"]), "trigger_when": body["trigger_when"],
                            "valid_days": int(body.get("valid_days", 5))}
                (self.data / "fake_orders.json").write_text(json.dumps([row, *rows]), encoding="utf-8")
                self.reply(200, row)
                if row["side"] == "chart":      # outside market hours nothing else builds a page opened here
                    fresh_page(self.data, row["symbol"])
                return None
            if self.path == "/api/plans":
                row = {"symbol": str(body["symbol"]).upper()[:20], "stop": float(body["stop"]), "target": float(body["target"]),
                       "qty": int(body["qty"]), "created_at": datetime.now(IST).isoformat()}
                rows = read_list(self.data / "my_plans.json")
                (self.data / "my_plans.json").write_text(json.dumps([row, *rows]), encoding="utf-8")
                return self.reply(200, row)
            if self.path == "/api/journal" and body["decision"] in DECISIONS:
                rows = read_journal(self.data)
                rows.insert(0, {"symbol": str(body["symbol"])[:40], "decision": body["decision"],
                                "note": str(body.get("note", ""))[:4000], "created_at": datetime.now(IST).isoformat()})
                (self.data / "journal.json").write_text(json.dumps(rows), encoding="utf-8")
                return self.reply(200, rows[0])
        except (ValueError, KeyError, TypeError):
            pass
        return self.reply(400, {"error": "bad request"})


BUILDING = threading.Lock()


def fresh_page(data: Path, symbol: str) -> None:
    """Build the page of a stock that has none yet, if nothing else is using the database."""
    with BUILDING:                                             # the chart and the chat may both ask for it
        build_page(data, symbol)


def build_page(data: Path, symbol: str) -> None:
    if not symbol.replace("&", "").replace("-", "").isalnum() or (data / "publish" / f"stock_{symbol}.json").is_file():
        return
    try:
        store = Store(data / "market.duckdb")
    except duckdb.IOException:
        return                                             # the answer will say what is missing
    try:
        pages, _ = documents.analyse(store, config.load(), [symbol], datetime.now(IST))
        documents.write_pages(pages, data / "publish")
    except (ValueError, KeyError):
        pass
    finally:
        store.db.close()


def read_journal(data: Path) -> list:
    return read_list(data / "journal.json")


def read_list(path: Path) -> list:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []


def serve(data: Path, port: int = 8765, say=print) -> int:
    site = ROOT / "web" / "app" / "dist"
    if not (site / "index.html").is_file():
        say("The web app is not built yet. In the web/app folder run: npm install, then npm run build")
        return 1
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, data=data, directory=str(site)))
    say(f"Open http://127.0.0.1:{port} in your browser. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
