"""The morning run: wait for the owner's Kite sign-in, then refresh the data.

It never signs in itself. On Windows it shows a reminder window while it waits.
"""

import sys
import threading
from datetime import datetime, time

from engine.ingest.candles import IST
from engine.kite import KiteError

REMINDER = "Trading research: please sign in. Open PowerShell and run: kite auth login"


def remind() -> None:
    if sys.platform == "win32":
        import ctypes

        show = ctypes.windll.user32.MessageBoxW
        threading.Thread(target=show, args=(0, REMINDER, "Sign in to Kite", 0x40040), daemon=True).start()


def signed_in(client) -> bool:
    try:
        status = client.doctor()
    except KiteError:
        return False
    return bool(status.get("ok") and (status.get("api") or {}).get("ok"))


def wait(client, config: dict, clock=lambda: datetime.now(IST), sleep=None, say=print, notify=remind) -> bool:
    """True once the session works; False if the deadline passes first."""
    import time as timer

    settings = config["paper"]["morning"]
    deadline = time.fromisoformat(settings["wait_for_sign_in_until"])
    reminded = False
    while True:
        if signed_in(client):
            return True
        if not reminded:
            say(REMINDER)
            notify()
            reminded = True
        if clock().time() >= deadline:
            return False
        (sleep or timer.sleep)(settings["check_every_minutes"] * 60)
