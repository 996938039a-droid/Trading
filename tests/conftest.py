"""Tests never touch the owner's secrets, switches or online accounts."""

import pytest

from engine import control, env
from engine.strategies import model


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(env, "ENV", tmp_path / ".env")
    monkeypatch.setattr(control, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(model, "CACHE", tmp_path / "model_ranking.json")
    for name in ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)
import pytest


@pytest.fixture(autouse=True)
def no_news_feeds(monkeypatch):
    """No test reads a real news feed."""
    from engine.news import watch

    monkeypatch.setattr(watch, "fetch", lambda url: b"<rss/>")


@pytest.fixture(autouse=True)
def no_yahoo(monkeypatch):
    """Looking up sectors and industries never touches the network in tests."""
    from engine.ingest import sectors

    monkeypatch.setattr(sectors, "lookup", lambda symbol: None)
    monkeypatch.setattr(sectors, "lookup_industry", lambda symbol: None)
