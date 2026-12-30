"""What Kite CLI may be asked to do. Anything not listed here is refused.

The check is an allowlist on every argument, so a new Kite write command, an extra flag
such as the live-send flag, or a value that looks like a flag is refused by default.
"""

import json
import re
from dataclasses import dataclass, field

INSTRUMENT = re.compile(r"(NSE|BSE|NFO|BFO|CDS|BCD|MCX|NCO|INDICES):[A-Z0-9][A-Z0-9 &_.\-]*")
SEARCH_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 &_.:\-]*")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
EXCHANGE = re.compile(r"NSE|BSE|NFO|BFO|CDS|BCD|MCX|NCO")
NUMBER = re.compile(r"[1-9]\d{0,6}")  # no zero: a zero limit or timeout means "run for ever"
TOKEN = re.compile(r"[1-9]\d{0,9}")  # Kite's instrument tokens go up to 10 digits
INTERVAL = re.compile(r"minute|3minute|5minute|10minute|15minute|30minute|60minute|day")


class RefusedCommand(Exception):
    """The command is not on the read-only list."""


@dataclass(frozen=True)
class Spec:
    options: dict = field(default_factory=dict)  # flag -> pattern, or None for an on/off flag
    required: tuple = ()
    positional: re.Pattern | None = None
    max_positional: int = 0
    rate: str = "other"


def _json_array(text):
    try:
        return isinstance(json.loads(text), list)
    except ValueError:
        return False


SEARCH = Spec({"--exchange": EXCHANGE, "--limit": NUMBER}, positional=SEARCH_TEXT, max_positional=1)

ALLOWED: dict[tuple[str, ...], Spec] = {
    ("doctor",): Spec(),
    ("portfolio", "holdings"): Spec(),
    ("portfolio", "positions"): Spec(),
    ("portfolio", "summary"): Spec(),
    ("user", "margins"): Spec({"--segment": re.compile("equity|commodity")}),
    ("market", "ltp"): Spec(positional=INSTRUMENT, max_positional=1000, rate="quote"),
    ("market", "ohlc"): Spec(positional=INSTRUMENT, max_positional=1000, rate="quote"),
    ("market", "quote"): Spec(positional=INSTRUMENT, max_positional=500, rate="quote"),
    ("market", "search"): SEARCH,
    ("market", "resolve"): SEARCH,
    ("historical", "candles"): Spec(
        {"--instrument-token": TOKEN, "--interval": INTERVAL, "--from": TIMESTAMP, "--to": TIMESTAMP, "--oi": None},
        required=("--instrument-token", "--interval", "--from", "--to"),
        rate="historical",
    ),
    ("stream", "ticks"): Spec(
        {"--mode": re.compile("ltp|quote|full"), "--limit": NUMBER, "--timeout-seconds": NUMBER},
        positional=INSTRUMENT,
        max_positional=3000,
    ),
    ("margins", "charges"): Spec({"--input-json": _json_array}, required=("--input-json",)),
}


def validate(args: list[str]) -> tuple[tuple[str, ...], Spec]:
    """Return the command and its spec, or raise RefusedCommand."""
    args = list(args)
    command = next((c for c in (tuple(args[:2]), tuple(args[:1])) if c in ALLOWED), None)
    if command is None:
        raise RefusedCommand(f"not on the read-only list: {' '.join(args[:2]) or '(nothing)'}")
    spec, rest = ALLOWED[command], args[len(command):]
    seen, positionals = set(), 0
    while rest:
        word = rest.pop(0)
        if word in spec.options and word not in seen:
            seen.add(word)
            rule = spec.options[word]
            if rule is None:
                continue
            value = rest.pop(0) if rest else ""
            good = rule(value) if callable(rule) else rule.fullmatch(value)
            if not good:
                raise RefusedCommand(f"bad value for {word}")
        elif spec.positional and spec.positional.fullmatch(word):
            positionals += 1
        else:
            raise RefusedCommand(f"not allowed for '{' '.join(command)}': {word}")
    if positionals > spec.max_positional or (spec.positional and not positionals):
        raise RefusedCommand(f"wrong number of values for '{' '.join(command)}'")
    missing = [flag for flag in spec.required if flag not in seen]
    if missing:
        raise RefusedCommand(f"missing {', '.join(missing)}")
    return command, spec
