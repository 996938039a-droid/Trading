"""The wrapper is tested with a fake program. No test runs kite or touches an account."""

import json
import subprocess

import pytest

from engine import cli
from engine.kite import KiteClient, KiteError, RefusedCommand, SessionExpired
from engine.kite.allowlist import ALLOWED


class Fake:
    """Stands in for subprocess.run and records what would have been started."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, argv, **options):
        self.calls.append(argv)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        code, body = reply
        return subprocess.CompletedProcess(argv, code, body if isinstance(body, str) else json.dumps(body), "")


class Clock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def make(*replies):
    fake, clock = Fake(*(replies or [(0, {})])), Clock()
    return KiteClient("kite", fake, clock, clock.sleep), fake, clock


def failure(kind, message):
    return (1, {"ok": False, "error": {"type": kind, "message": message}})


# Every command in Kite CLI's reference that writes, signs in, or shows secrets.
FORBIDDEN = [
    "orders place", "orders modify", "orders cancel", "orders list", "orders get", "orders trades", "order place",
    "portfolio convert", "portfolio authorise", "portfolio auctions", "pf convert",
    "gtt place", "gtt modify", "gtt delete", "gtt list", "gtts delete",
    "alerts create", "alerts modify", "alerts delete", "alerts enable", "alerts disable",
    "watchlist create", "watchlist rename", "watchlist delete", "watchlist add", "watchlist remove",
    "request get", "request post", "request put", "request delete", "api post",
    "auth login", "auth logout", "config show", "config path", "tui", "stream tui", "upgrade",
    "mf orders", "margins orders", "margins basket", "market cache", "user profile", "",
]


@pytest.mark.parametrize("command", FORBIDDEN)
def test_every_write_command_is_refused_and_nothing_starts(command):
    client, fake, _ = make()
    with pytest.raises(RefusedCommand):
        client.run(command.split())
    assert fake.calls == []


@pytest.mark.parametrize("command", sorted(ALLOWED))
def test_live_send_flag_is_refused_on_every_allowed_command(command):
    client, fake, _ = make()
    with pytest.raises(RefusedCommand):
        client.run([*command, "--confirm"])
    assert fake.calls == []


@pytest.mark.parametrize("args", [
    ["market", "ltp", "--confirm"],
    ["market", "ltp", "NSE:INFY", "--config", "x.json"],
    ["market", "search", "--reveal"],
    ["market", "search", "infy", "--limit", "--confirm"],
    ["user", "margins", "--segment", "--confirm"],
    ["doctor", "--json"],
    ["margins", "charges", "--input-json", "--confirm"],
    ["margins", "charges", "--file", "orders.json"],
    ["stream", "ticks", "NSE:INFY", "--limit", "0"],
    ["historical", "candles", "--interval", "day"],
    ["market", "ltp"],
    ["--confirm", "doctor"],
    ["--json", "orders", "place"],
])
def test_extra_flags_and_bad_values_are_refused(args):
    client, fake, _ = make()
    with pytest.raises(RefusedCommand):
        client.run(args)
    assert fake.calls == []


def test_every_named_call_passes_its_own_check():
    client, fake, _ = make((0, {"ok": True}))
    client.doctor(), client.holdings(), client.positions(), client.portfolio_summary(), client.margins()
    client.ltp(["NSE:INFY"]), client.ohlc(["NSE:M&M"]), client.quote(["NSE:NIFTY 50"])
    client.search("infosys"), client.resolve("NSE:BAJAJ-AUTO")
    client.candles(408065, "day", "2026-01-01 00:00:00", "2026-03-31 23:59:59", oi=True)
    client.ticks(["NSE:INFY"]), client.charges([{"tradingsymbol": "INFY", "quantity": 1}])
    assert len(fake.calls) == 13
    assert all(call[:2] == ["kite", "--json"] and "--confirm" not in call for call in fake.calls)


def test_history_is_held_to_three_requests_a_second():
    client, _, clock = make((0, []))
    for _ in range(4):
        client.candles(1, "day", "2026-01-01 00:00:00", "2026-01-02 00:00:00")
    assert clock.now == pytest.approx(1.0)


def test_quotes_are_held_to_one_a_second():
    client, _, clock = make((0, {}))
    client.ltp(["NSE:INFY"]), client.quote(["NSE:INFY"])
    assert clock.now == pytest.approx(1.0)


def test_temporary_error_is_retried_then_succeeds():
    client, fake, clock = make(failure("NetworkException", "Too many requests"), (0, {"a": 1}))
    assert client.holdings() == {"a": 1}
    assert len(fake.calls) == 2 and 1 in clock.slept


def test_retries_stop_after_three():
    client, fake, _ = make(subprocess.TimeoutExpired("kite", 60))
    with pytest.raises(KiteError, match="Timeout"):
        client.holdings()
    assert len(fake.calls) == 3


@pytest.mark.parametrize("kind", ["InputException", "CloudflareBlocked"])
def test_other_errors_are_not_retried(kind):
    client, fake, _ = make(failure(kind, "no"))
    with pytest.raises(KiteError):
        client.holdings()
    assert len(fake.calls) == 1


@pytest.mark.parametrize("kind,message", [
    ("MissingSession", "not logged in; run `kite auth login`"),
    ("Error", "session expired; run `kite auth login`"),
    ("TokenException", "Incorrect api_key or access_token"),
])
def test_session_errors_say_what_to_do(kind, message):
    client, fake, _ = make(failure(kind, message))
    with pytest.raises(SessionExpired, match="kite auth login"):
        client.holdings()
    assert len(fake.calls) == 1


def test_unreadable_output_is_an_error():
    client, _, _ = make((1, "not json"))
    with pytest.raises(KiteError, match="BadOutput"):
        client.holdings()


# Shape taken from the doctor command in Kite CLI's source (src/commands/config_cmd.rs).
DOCTOR = {
    "ok": True, "version": "0.3.3", "setup": [],
    "api": {"checked": True, "ok": True, "endpoint": "/user/margins"},
    "auth": {"api_key": "SECRET-KEY", "user_id": {"value": "SECRET-ID"}},
}


def test_doctor_keeps_keys_and_ids_out():
    client, _, _ = make((0, DOCTOR))
    assert "SECRET" not in json.dumps(client.doctor())


def test_tr_doctor_reports_a_working_session(capsys):
    client, _, _ = make((0, DOCTOR))
    assert cli.main(["doctor"], client) == 0
    out = capsys.readouterr().out
    assert "Kite session: working" in out and "SECRET" not in out


def test_tr_doctor_reports_a_missing_session(capsys):
    body = DOCTOR | {"ok": False, "setup": ["run `kite auth login`"], "api": {"checked": False}}
    client, _, _ = make((1, body))
    assert cli.main(["doctor"], client) == 1
    assert "kite auth login" in capsys.readouterr().out


@pytest.mark.parametrize("token", [408065, 195204609, 4294967295])
def test_long_instrument_tokens_are_accepted(token):
    client, fake, _ = make((0, []))
    client.candles(token, "day", "2026-01-01 00:00:00", "2026-01-02 00:00:00")
    assert str(token) in fake.calls[0]
