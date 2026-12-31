"""Tests never touch the owner's secrets, switches or online accounts."""

import pytest

from engine import control, env


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(env, "ENV", tmp_path / ".env")
    monkeypatch.setattr(control, "STATE", tmp_path / "state.json")
    for name in ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)
