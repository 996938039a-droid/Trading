"""Phone alerts through a Telegram bot. Without a token in .env, alerts are only printed.

The only command read back is /pause or /resume, and only from the owner's chat.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from engine import control, env
from engine.alerts import push
from engine.ingest.store import Store, utc


def call(token: str, method: str, fields: dict) -> dict:
    data = urllib.parse.urlencode(fields).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/{method}", data=data, timeout=20) as reply:
        return json.load(reply)


def send(text: str, say=print, api=call, path: str = "") -> bool:
    """To the app's notifications and, if set up, Telegram. True if either took it."""
    pushed = push.send(text, path, say=say)
    return message(text, say, api) or pushed


def message(text: str, say=print, api=call) -> bool:
    token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    try:
        api(token, "sendMessage", {"chat_id": chat, "text": text[:4000]})
    except (urllib.error.URLError, OSError, ValueError) as error:
        say(f"  phone alert failed: {type(error).__name__}")  # the error text could hold the token
        return False
    return True


def once(store: Store, key: str, text: str, now: datetime, say=print, api=call, path: str = "") -> bool:
    """Send an alert for an event only the first time, with the time on it."""
    if store.query("select 1 from sent_alerts where key = ?", key):
        return False
    say(f"  alert: {text}")
    if send(f"{text}\n{now:%d %b %H:%M} India time. Fake money.", say=say, api=api, path=path):
        store.put("sent_alerts", [{"key": key, "sent_at": utc(now)}])
        return True
    return False


def commands(say=print, api=call) -> None:
    """Obey /pause and /resume from the owner's chat."""
    token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return
    try:
        updates = api(token, "getUpdates", {"timeout": 0}).get("result", [])
        last = None
        for update in updates:
            message = update.get("message") or {}
            last = update["update_id"]
            if str((message.get("chat") or {}).get("id")) != chat:
                continue
            word = (message.get("text") or "").strip().lower()
            if word in ("/pause", "/resume"):
                control.set_paused(word == "/pause")
                say(f"  {word[1:]}d from the phone")
                api(token, "sendMessage", {"chat_id": chat, "text": f"New signals are {'paused' if word == '/pause' else 'on'}."})
        if last is not None:
            api(token, "getUpdates", {"offset": last + 1, "timeout": 0})  # marks them as read
    except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
        say(f"  could not read phone commands: {type(error).__name__}")


def chat_ids(say=print, api=call) -> int:
    token = env.get("TELEGRAM_BOT_TOKEN")
    if not token:
        say("Put TELEGRAM_BOT_TOKEN in .env first, then send your bot any message.")
        return 1
    found = {(u.get("message") or {}).get("chat", {}).get("id") for u in api(token, "getUpdates", {"timeout": 0})["result"]}
    found.discard(None)
    say("\n".join(f"TELEGRAM_CHAT_ID={i}" for i in found) if found else "No messages yet. Send your bot a message and retry.")
    return 0
