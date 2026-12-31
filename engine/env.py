"""Reads the owner's .env file for the program's own use. Values are never printed."""

import os
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"


def get(name: str, path: Path | None = None) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    try:
        lines = (path or ENV).read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key.strip() == name:
            return value.strip().strip('"').strip("'") or None
    return None
