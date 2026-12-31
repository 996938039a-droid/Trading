"""The kill switch: while on, no new fake orders are written. Existing holdings still follow their exits."""

import json
from pathlib import Path

STATE = Path(__file__).resolve().parents[1] / "data" / "state.json"


def paused(path: Path | None = None) -> bool:
    path = path or STATE
    try:
        return bool(json.loads(path.read_text(encoding="utf-8")).get("paused"))
    except FileNotFoundError:
        return False
    except (ValueError, AttributeError):
        return True  # unreadable: be careful and stay paused


def set_paused(value: bool, path: Path | None = None) -> None:
    path = path or STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"paused": value}), encoding="utf-8")
