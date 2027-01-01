"""Answers the questions asked in the online app, with the model on this computer."""

import time
from datetime import datetime, timedelta, timezone

from engine import chat, config as config_, live
from engine.ingest.candles import IST
from engine.publish import cloud, server

SAVE_EVERY = 10          # seconds between saving the answer so far, so the app can show it growing


def change(request, where: str, body: dict, prefer: str = "return=minimal"):
    return request("PATCH", f"chat_questions?{where}", body | {"updated_at": datetime.now(timezone.utc).isoformat()}, prefer)


def claim(request=cloud.call) -> dict | None:
    """The oldest waiting question, marked as ours. Also closes ones left half done by a crash or sleep."""
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    change(request, f"status=eq.answering&updated_at=lt.{old}",
           {"status": "failed", "error": "Your computer stopped while answering. Ask again."})
    found = request("GET", "chat_questions?select=id&status=eq.waiting&order=created_at&limit=1") or []
    if not found:
        return None
    mine = change(request, f"id=eq.{found[0]['id']}&status=eq.waiting", {"status": "answering"}, "return=representation")
    return mine[0] if mine else None


def answer(row: dict, data_dir, request=cloud.call, model=chat.ask, build=server.fresh_page, clock=time.monotonic) -> None:
    config = chat.settings()
    if live.market_open(config_.load(), datetime.now(IST)):
        config["threads"] = config["market_threads"]      # leave more of the computer to live prices
    symbol = row.get("symbol") or ""
    build(data_dir, symbol)
    found, saved = {"answer": "", "thinking": ""}, clock()
    where = f"id=eq.{row['id']}"
    body = {"question": row["question"], "symbol": symbol, "history": row.get("history") or []}
    try:
        for piece in chat.answer(data_dir, body, config, model):
            if "meta" in piece:
                change(request, where, {"meta": piece["meta"]})
            elif "text" in piece or "thinking" in piece:
                found["answer"] += piece.get("text", "")
                found["thinking"] += piece.get("thinking", "")
                if clock() - saved >= SAVE_EVERY:
                    saved = clock()
                    change(request, where, found)
            elif "error" in piece:
                return change(request, where, found | {"status": "failed", "error": piece["error"]})
            elif "done" in piece:
                return change(request, where, found | {"status": "done", "unmatched": piece["done"]["unmatched"]})
    except Exception as error:      # the person must not be left waiting for ever
        change(request, where, found | {"status": "failed", "error": f"It failed: {type(error).__name__}"})
        raise


def waiting(data_dir, say=print, request=cloud.call, **with_) -> int:
    """Answer everything waiting, one at a time."""
    count = 0
    while row := claim(request):
        say(f"Answering a question about {row.get('symbol') or 'your account'}")
        answer(row, data_dir, request, **with_)
        count += 1
    return count
