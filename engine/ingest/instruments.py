"""The list of NSE stocks, built from Kite's own instrument list.

Only `market search` is used (it is on the read-only list). Searching NSE for every
letter and digit in turn returns every NSE row.
"""

import re
from string import ascii_uppercase, digits

EVERYTHING = 200_000


def all_nse(client) -> dict[str, dict]:
    found = {}
    for letter in ascii_uppercase + digits:
        for row in client.search(f"NSE:{letter}", limit=EVERYTHING)["matches"]:
            if row["exchange"] == "NSE":
                found[row["tradingsymbol"]] = row
    return found


def stocks(rows: dict[str, dict], rules: dict) -> list[dict]:
    """Keep company shares only."""
    suffix, symbol, name = (re.compile(rules[k], re.IGNORECASE)
                            for k in ("exclude_suffix", "exclude_symbol", "exclude_name"))
    return sorted(
        (row for row in rows.values()
         if row.get("segment") == "NSE" and row.get("instrument_type") == "EQ" and row.get("name")
         and not suffix.search(row["tradingsymbol"]) and not symbol.search(row["tradingsymbol"])
         and not name.search(row["name"])),
        key=lambda row: row["tradingsymbol"],
    )
