"""The web search run's way into the database: directly, or through the live program while that holds it.

Only one program can have the database open, and live prices hold it all through market hours. The run then
leaves a request here; the live program serves it between price rounds and writes back what it would have said.
"""

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from engine.ingest.store import Store, utc
from engine.news import findings, worklist

WAIT_SECONDS = 100     # under the two minutes a search run allows a command


def run(store: Store, loaded: dict, step: str, now: datetime, data_dir: Path, say=print) -> set[str]:
    """`tr collect plan` or `load`. Returns the companies that got something new."""
    inbox = data_dir / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    if step == "plan":
        plan = worklist.build(store, loaded, now)
        plan["names"] = {s: plan["names"].get(s) for s in plan["companies"]}
        (inbox / "worklist.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
        say(f"Wrote data/inbox/worklist.json: {len(plan['companies'])} companies still to check")
        return set()
    found = inbox / "findings.jsonl"
    lines = found.read_text(encoding="utf-8-sig").splitlines()
    symbols = {r[0] for r in store.query("select symbol from companies union select symbol from pools")}
    stored, refused = findings.load(store, loaded, lines, symbols, now)
    for line in refused:
        say(f"  refused {line}")
    say(f"Stored: {stored or 'nothing'}. Refused: {len(refused)}")
    found.replace(inbox / f"findings-{now:%Y%m%d-%H%M%S}.done.jsonl")
    plan = worklist.build(store, loaded, now)
    left = plan["checks_due"]
    if plan["need_company_figures"]:
        say(f"Company figures still missing: {', '.join(plan['need_company_figures'])} (try each once, or say why not)")
    say(f"Still to check: {len(left)} companies" + (f": {', '.join(left)}" if left else ". The list is finished."))
    got = set()
    for line in lines:
        try:
            got.add(str(json.loads(line)["symbol"]).upper())
        except (ValueError, KeyError, TypeError):
            continue
    return got & symbols


def hand_over(step: str, data_dir: Path, say=print, wait: float = WAIT_SECONDS, sleep=time.sleep) -> bool:
    """Ask the program holding the database to do this step. False if nothing answered."""
    inbox = data_dir / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    request, reply = inbox / f"request-{step}", inbox / f"reply-{step}.txt"
    reply.unlink(missing_ok=True)
    request.write_text(step, encoding="utf-8")
    for _ in range(int(wait / 2)):
        sleep(2)
        if not request.exists() and reply.is_file():
            say(reply.read_text(encoding="utf-8"))
            return True
    request.unlink(missing_ok=True)
    return False


def serve(store: Store, loaded: dict, data_dir: Path, now: datetime, say=print) -> set[str]:
    """Called by the live program between price rounds. Never lets a bad request stop the prices."""
    got = set()
    for step in ("load", "plan"):
        request = data_dir / "inbox" / f"request-{step}"
        if not request.exists():
            continue
        said = []
        try:
            got |= run(store, loaded, step, now, data_dir, said.append)
        except Exception as error:  # the price loop must carry on
            said.append(f"Could not {step}: {type(error).__name__}: {error}")
            say(f"  news {said[-1]}")
        (data_dir / "inbox" / f"reply-{step}.txt").write_text("\n".join(said), encoding="utf-8")
        request.unlink(missing_ok=True)
    # their stock pages are rebuilt like pages asked for in the app, a few each round
    for symbol in sorted(got):
        if (data_dir / "publish" / f"stock_{symbol}.json").is_file():
            store.put("paper_requests", [{"id": f"news-{symbol}-{now:%Y%m%d%H%M%S}", "symbol": symbol, "side": "chart",
                                          "created_at": utc(now - timedelta(days=1)), "status": "waiting"}])
    return got
