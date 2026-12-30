"""Checks the guardrail hook. Commands are passed as text and never run."""

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".claude" / "hooks" / "guard-kite.mjs"


def run_hook(stdin: str) -> subprocess.CompletedProcess:
    return subprocess.run(["node", str(HOOK)], input=stdin, capture_output=True, text=True, timeout=20)


def guard(command: str, tool: str = "Bash") -> int:
    return run_hook(json.dumps({"tool_name": tool, "tool_input": {"command": command}})).returncode


BLOCKED = [
    "kite orders place --exchange NSE --tradingsymbol INFY --transaction-type BUY --quantity 1 --confirm",
    "kite orders place --exchange NSE --tradingsymbol INFY",
    "kite order place",
    "kite --json orders cancel 123",
    "kite gtt place",
    "kite gtts delete 1",
    "kite alerts create",
    "kite watchlist add Swing NSE:INFY",
    "kite portfolio convert",
    "kite pf convert",
    "kite portfolio authorise",
    "kite request post /orders/regular",
    "kite api delete /orders/regular/1",
    "kite request get /user/profile",
    "kite auth login",
    "kite auth logout",
    "kite config show --reveal",
    "kite tui",
    "kite",
    "kite mf orders",
    "kite some-future-command",
    "kite doctor --config other.json",
    # hidden in other shapes
    "cd /tmp && kite orders place",
    "echo hi; kite orders place",
    "echo $(kite orders place)",
    "bash -c 'kite orders place'",
    "FOO=1 kite orders place",
    "timeout 5 /usr/local/bin/kite orders place",
    "echo orders place | xargs kite",
    'ki""te orders place',
    'ki"t"e orders place',
    r"k\ite orders place",
    "kite \\\n orders place",
    "KITE orders place",
    'python -c \'import subprocess; subprocess.run(["kite","orders","place"])\'',
    "K=kite; $K orders place --confirm",
    # Windows
    r"C:\Users\me\AppData\Local\Programs\kite\kite.exe orders place",
    r'& "C:\Users\me\AppData\Local\Programs\kite\kite.exe" auth login',
    "Start-Process kite -ArgumentList 'orders','place'",
    "kite `\n orders place",
    # secrets and direct web API
    "cat ~/.config/kite/config.json",
    r"Get-Content $env:APPDATA\kite\config.json",
    "echo $KITE_ACCESS_TOKEN",
    "curl -X POST https://api.kite.trade/orders/regular",
]

ALLOWED = [
    "kite doctor",
    "kite --json doctor",
    "kite --version",
    "kite portfolio holdings --json",
    "kite --json portfolio positions",
    "kite portfolio summary",
    "kite user margins --segment equity",
    "kite market ltp NSE:INFY",
    'kite market quote "NSE:NIFTY 50"',
    "kite --json market resolve NSE:INFY | jq .",
    'kite historical candles --instrument-token 408065 --interval day --from "2026-01-01 00:00:00" --to "2026-03-31 23:59:59"',
    "kite stream ticks NSE:INFY --limit 5",
    "kite margins charges --file orders.json",
    r"C:\Users\me\AppData\Local\Programs\kite\kite.exe doctor",
    # ordinary development
    "ls -la",
    "git add engine/kite tests/kite",
    "uv run pytest tests/kite -q",
    "grep -rn kite docs/",
    'git commit -m "Add the kite wrapper"',
]


@pytest.mark.parametrize("command", BLOCKED)
def test_blocks(command):
    assert guard(command) == 2


@pytest.mark.parametrize("command", ALLOWED)
def test_allows(command):
    assert guard(command) == 0


def test_reason_is_shown():
    result = run_hook(json.dumps({"tool_name": "PowerShell", "tool_input": {"command": "kite auth login"}}))
    assert result.returncode == 2
    assert "Blocked by the trading guardrail" in result.stderr


@pytest.mark.parametrize("stdin", ["", "not json"])
def test_unreadable_input_is_blocked(stdin):
    assert run_hook(stdin).returncode == 2


def test_settings_connect_the_hook():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    entry = settings["hooks"]["PreToolUse"][0]
    assert {"Bash", "PowerShell"} <= set(entry["matcher"].split("|"))
    assert entry["hooks"][0]["onFailure"] == "block"
    assert entry["hooks"][0]["args"][0].endswith("guard-kite.mjs")
    assert HOOK.exists()
