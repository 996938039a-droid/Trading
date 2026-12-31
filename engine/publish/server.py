"""Serves the web app on this computer only, with the published documents and a local journal."""

import json
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine import control
from engine.ingest.candles import IST

ROOT = Path(__file__).resolve().parents[2]
DECISIONS = {"take", "skip", "note"}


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

    def local(self) -> bool:
        return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "local only"})
        path = self.path.split("?")[0]
        if path == "/api/journal":
            return self.reply(200, read_journal(self.data))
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
        if not self.local() or self.headers.get("Content-Type") != "application/json":
            return self.reply(403, {"error": "refused"})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
            if self.path == "/api/paused":
                control.set_paused(bool(body["paused"]), self.data / "state.json")
                return self.reply(200, {"paused": bool(body["paused"])})
            if self.path == "/api/journal" and body["decision"] in DECISIONS:
                rows = read_journal(self.data)
                rows.insert(0, {"symbol": str(body["symbol"])[:40], "decision": body["decision"],
                                "note": str(body.get("note", ""))[:4000], "created_at": datetime.now(IST).isoformat()})
                (self.data / "journal.json").write_text(json.dumps(rows), encoding="utf-8")
                return self.reply(200, rows[0])
        except (ValueError, KeyError, TypeError):
            pass
        return self.reply(400, {"error": "bad request"})


def read_journal(data: Path) -> list:
    try:
        return json.loads((data / "journal.json").read_text(encoding="utf-8"))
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
