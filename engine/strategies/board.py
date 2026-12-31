"""Every fake account side by side, so it is plain which one makes money."""

import json
from pathlib import Path

from engine.ingest.store import Store

SAYS = {
    "current": "The swing screen's ideas: trend, strength, then a breakout or pullback. Stop and target from the usual daily range.",
    "patient": "The same ideas, only in rising markets and the strongest stocks, held longer.",
    "vcp": "A strong uptrend whose swings get tighter and quieter, bought when it breaks out on volume.",
    "flag": "A sharp rise, a short quiet pullback to the 20-day average, bought on a turning candle.",
    "double_bottom": "Two lows at the same level, bought when the price closes above the middle peak on volume.",
    "stage2": "A months-long flat base broken on heavy weekly volume, held while above the 30-week average.",
    "pullback40": "A rising stock that dips to its 40-week average and turns up.",
    "orb": "A busy stock that breaks above its first 15 minutes, out the same day.",
    "vwap": "A stock holding above the day's average price, bought as it bounces off it.",
    "prior_high": "A break of yesterday's high on a burst of volume.",
    "mine": "What you asked to fake buy and sell.",
}
EARLIER = {"current": "Lost about 80% from 2011 to 2026 in the first backtest.",
           "patient": "Best of 14 changes tried, but did not beat Nifty 50 on the later years.",
           "orb": "Lost 2.1% over the last 60 days, and 87% over 2015 to 2026."}


def build(store: Store, config: dict, book: dict, data_dir: Path) -> dict:
    try:
        tested = json.loads((data_dir / "strategy_test.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        tested = {"made": None, "results": {}}
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    strategies = config["strategies"]
    accounts = {d["desk"]: d for d in book["desks"]}
    names = {"current": "Swing screen (current rules)", "patient": "Swing screen (patient rules)",
             "orb": "Opening range breakout", "mine": "My fake trades"}
    names |= {k: v["name"] for k, v in (strategies["daily"] | strategies["intraday"]).items()}
    terms = {"current": "swing", "patient": "swing", "orb": "intraday", "mine": "yours"}
    terms |= {k: v["term"] for k, v in strategies["daily"].items()} | dict.fromkeys(strategies["intraday"], "intraday")
    rows = []
    for key in ["orb", *strategies["intraday"], *[k for k in accounts if k != "mine"], "mine"]:
        if key in accounts:
            found = accounts[key]
            trades = store.query("select symbol, entry_day, exit_day, qty, entry, exit, why, pnl from paper_trades "
                                 "where desk = ? order by exit_day", key)
            charges = store.query("select coalesce(sum(charges), 0) from paper_fills where desk = ?", key)[0][0]
            value, curve, holdings = found["value"], found["curve"], found["holdings"]
        else:
            table, where, args = (("intraday_trades", "", []) if key == "orb"
                                  else ("intraday_strategy_trades", " where strategy = ?", [key]))
            trades = store.query(f"select symbol, day, day, qty, entry, exit, why, pnl from {table}{where} order by day", *args)
            charges = (0 if key == "orb" else
                       store.query(f"select coalesce(sum(charges), 0) from {table}{where}", *args)[0][0])
            value, curve, holdings = float(start), [], []
            for t in trades:
                value += t[7]
                if curve and curve[-1]["date"] == t[1]:
                    curve[-1]["value"] = value
                else:
                    curve.append({"date": t[1], "value": value, "nifty": None})
        nifty = next((c["nifty"] for c in reversed(curve) if c.get("nifty")), None)
        rows.append({
            "key": key, "name": names.get(key, key), "term": terms.get(key, "swing"), "says": SAYS.get(key, ""),
            "value": value, "change": 100 * (value / start - 1), "nifty": 100 * (nifty / start - 1) if nifty else None,
            "trades": len(trades), "wins": sum(t[7] > 0 for t in trades), "charges": charges or None,
            "open": len(holdings), "curve": curve, "holdings": holdings,
            "closed": [dict(zip("symbol entry_day exit_day qty entry exit why pnl".split(), t)) for t in trades[-50:]],
            "test": tested["results"].get(key), "earlier": EARLIER.get(key),
        })
    return {"rows": rows, "tested": tested["made"]}
