"""Every fake account side by side, so it is plain which one makes money."""

import json
from pathlib import Path

from engine.ingest.store import Store

SAYS = {
    "current": "The swing screen's ideas: trend, strength, then a breakout or pullback. Entry, stop and target from the chart.",
    "envelope": "The swing screen's ideas, leaving out any stock already above the top envelope line.",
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
    "pb_ema": "A rising stock that dips to its 200-day band a second time and closes back above it. Did not pass the past test.",
    "momentum": "The 15 stocks that rose most steadily over a year, changed once a month. Did not pass the past test.",
    "momentum_filtered": "The same, but all cash while the Nifty is weak. Did not pass the past test.",
    "speedup": "Your idea: buy when the rise of the 20-day average speeds up, sell as it flattens. Did not pass the past test.",
    "model": "The 15 stocks a machine learning model ranks highest, changed once a month. Did not pass the past test.",
}
MOMENTUM = ["Once a month, rank the liquid stocks by the past year's rise (leaving out the latest month) against how much they swing.",
            "Buy the top 15 in equal amounts at the next open. Keep a holding while it stays in the top 30.",
            "No stop or target: a stock is sold only when it drops down the list."]
RULES = {
    "momentum": MOMENTUM,
    "momentum_filtered": MOMENTUM + ["Sell everything and wait in cash while the Nifty is below its 200-day average (checked monthly)."],
    "model": ["Once a month, a model trained on past years ranks the liquid stocks, mostly from their price and volume.",
              "Buy the top 15 in equal amounts at the next open. Keep a holding while it stays in the top 30.",
              "No stop or target: a stock is sold only when it drops down the list.",
              "Added on 1 January 2027 to test the model on new prices. Months of trading are needed before this says much."],
    "pb_ema": ["The 500 most traded stocks, only while the Nifty is above its 200-day average.",
               "Band: the 200-day moving average of daily highs on top, of daily closes below (the TradingView PB EMA).",
               "Buy when: the band is rising, the stock mostly closed above it for 20 days, today dips into it and closes above it, and it had also touched it 6 to 65 days earlier.",
               "Stop: one usual daily move under the band. Sell at the next open after a close below the band. No target.",
               "The buy and sell rules are ours: the indicator states none. Added on 2 January 2027 to see how it does on new prices."],
    "speedup": ["The 500 most traded stocks, only while the Nifty is above its 200-day average.",
                "Speed-up: how much the slope of the 20-day average has changed over 5 days.",
                "Buy when: it has been clearly speeding up for 3 days, the average is rising, the 50-day average is rising and the price is just above the 20-day average.",
                "Sell half when it stops speeding up for 2 days. Sell the rest when the average turns flat or down for 2 days.",
                "Stop: 2 usual daily moves under the buy price. At most 10 stocks, 10% in one, 25% in one sector, 1% at risk a trade."],
    "current": ["Looks at: the 500 most traded stocks.", "Trend: price above its 50-day average, and that above the 200-day.",
                "Strength: rose more than 70 in 100 stocks over three months.", "Buy when: it breaks its 20-day high on 1.5 times usual volume, or dips to its 20-day average and holds. The total score must be 65 or more.",
                "Buy: only if the price rises through the chart pattern's breakout or the nearest resistance, within 5 days.",
                "Stop: under the pattern or the nearest support, at most 8% away. Target: from the pattern or the next resistance.", "Sell at the stop, the target or after 20 trading days. Half size when the market is falling."],
    "envelope": ["The same ideas, entry, stop and target as Swing screen (chart levels).",
                 "One difference: no buy when the last close is more than 3% above its 20-day average (the top envelope line).",
                 "Added on 1 January 2027 after a past test of 8 band ideas. It was the best of them, so part of its result may be luck."],
    "patient": ["The same swing ideas, bought at the next open, with four changes.", "Only while the market is rising.", "Only the strongest 10 in 100 stocks.",
                "Wider stop (3 usual daily moves) and a target 3 times the risk, with no rising stop.", "Held up to 60 trading days."],
    "vcp": ["Trend: price above the 50, 150 and 200-day averages in that order, the 200-day rising, near the year's high.",
            "Pattern: three 10-day ranges, each tighter than the one before, on quieter volume.", "Buy when: it closes above the last 10 days' high on 1.5 times usual volume.",
            "Stop: the low of the last range, at most 8% away.", "Sell when: it closes below the 50-day average, or after 60 trading days."],
    "flag": ["First: a rise of 15% or more within 20 days.", "Then: 3 to 10 days of quiet pullback, giving back at most half, down to the 20-day average.",
             "Buy when: a turning candle appears (swallows yesterday's fall, has a long lower tail, or closes above yesterday's high).",
             "Stop: the pullback's low, at most 8% away. Target: twice the risk.", "Sell after 20 trading days if neither is reached."],
    "double_bottom": ["Two lows within 3% of each other, 10 to 60 days apart, with a peak between them at least 8% higher.", "The stock is above its 200-day average.",
                      "Buy when: it first closes above that middle peak on 1.5 times usual volume.", "Stop: the second low, at most 8% away.",
                      "Target: the height of the pattern added to the peak. Sell after 60 trading days."],
    "stage2": ["A flat base of 26 weeks, no deeper than 35%.", "Buy when: a week closes above the base on twice the usual volume, above a rising 30-week average.",
               "Stop: just under the average, at most 15% away.", "Sell when: a week closes below the 30-week average."],
    "pullback40": ["Up at least 20% over a year, with the 40-week average rising.", "Buy when: a week dips to within 3% of that average and closes higher.",
                   "Stop: 8% under the average, at most 15% below the price.", "Sell when: a week closes 5% below the average."],
    "orb": ["Only stocks that gapped up 1% or trade twice their usual volume.", "Buy when: a minute closes above the first 15 minutes' high and above the day's average price.",
            "Stop: the low of the first 15 minutes. Target: 1.5 times the risk.", "Everything is sold by 3:10. No new buys after 2:30."],
    "vwap": ["Same busy stocks. After 30 minutes, the price has mostly stayed above the day's average price.", "Buy when: it dips to that average and closes above the last 5 minutes' high.",
             "Stop: the low of the last 10 minutes. Target: twice the risk. Sold by 3:10."],
    "prior_high": ["Same busy stocks.", "Buy when: the price crosses yesterday's high on twice the usual minute volume.",
                   "Stop: the low of the last 10 minutes. Target: twice the risk. Sold by 3:10."],
    "mine": ["Your own choices. In market hours a fake buy or sell fills at the live price within a minute.",
             "At most 10% of the account in one stock and 8 stocks at once.", "A stop or target you set sells automatically while your computer is running."],
}
EARLIER = {"pb_ema": "Past test: +10.4% a year (2011-2018) and +20.9% (2019-2026), with a 34% fall. Only 1 trade in 5 won, and its lead over holding the same stocks could easily be luck.",
           "model": "Past test: +15.5% a year (2011-2018) and +25.0% (2019-2026), with a 36% fall. Plain momentum did better in both periods.",
           "speedup": "Past test: -0.2% a year (2011-2018) and +3.3% (2019-2026), while Nifty rose 7% and 11%. Selling everything at the first sign of slowing did worse.",
           "envelope": "Past test: +1.8% a year (2011-2018) and +2.5% (2019-2026), against -10.0% and -3.0% without the skip. Still behind the Nifty.",
           "current": "Past test of the chart levels: lost 10% a year (2011-2018) and 3% a year (2019-2026), while Nifty rose 7% and 11%.",
           "patient": "Best of 14 changes tried, but did not beat Nifty 50 on the later years.",
           "orb": "Lost 2.1% over the last 60 days, and 87% over 2015 to 2026."}


def _past(early: float, late: float, fall: float, trades: int, won: float, failed: list) -> dict:
    return {"passes": False, "failed": failed, "worst_fall": fall, "trades": trades, "win_pct": won,
            "halves": [{"from": 2011, "to": 2018, "per_year": early, "nifty": 7.4, "pool": 10.0},
                       {"from": 2019, "to": 2026, "per_year": late, "nifty": 11.1, "pool": 16.8}]}


# the studies of 1 and 2 Jan 2027 (engine/backtest/candidates.py, ml_full.py and speedup.py), after charges
STUDIED = {"model": _past(15.5, 25.0, 36, 1387, 58, ["fell 36% from a peak", "its lead over the pool could easily be luck",
                                                 "made less than plain momentum in both periods"]),
           "speedup": _past(-0.2, 3.3, 32, 1532, 38, ["did not beat the Nifty in either period", "made less than buying every stock equally"]),
           "envelope": _past(1.8, 2.5, 36, 1303, 44, ["did not beat the Nifty in either period", "fell 36% from a peak"]),
           "momentum": _past(19.4, 31.4, 52, 503, 54, ["fell 52% from a peak"]),
           "momentum_filtered": _past(13.6, 21.5, 37, 571, 53, ["fell 37% from a peak", "its lead over the pool could easily be luck"])}
STUDIED["pb_ema"] = _past(10.4, 20.9, 34, 497, 21, ["its lead over the pool could easily be luck"])
STUDIED["pb_ema"]["halves"][0]["pool"] = 9.9    # that study's own figure for the early years


def build(store: Store, config: dict, book: dict, data_dir: Path) -> dict:
    try:
        tested = json.loads((data_dir / "strategy_test.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        tested = {"made": None, "results": {}}
    start = config["rules"]["risk"]["starting_cash_per_desk"]
    strategies = config["strategies"]
    accounts = {d["desk"]: d for d in book["desks"]}
    names = {"current": "Swing screen (chart levels)", "envelope": "Swing, skipping above the envelope", "patient": "Swing screen (patient rules)",
             "orb": "Opening range breakout", "mine": "My fake trades"}
    names |= {k: v["name"] for k, v in (strategies["daily"] | strategies["monthly"] | strategies["curve"] | strategies["intraday"]).items()}
    terms = {"current": "swing", "envelope": "swing", "patient": "swing", "orb": "intraday", "mine": "yours"}
    terms |= {k: v["term"] for k, v in (strategies["daily"] | strategies["monthly"] | strategies["curve"]).items()} | dict.fromkeys(strategies["intraday"], "intraday")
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
            "key": key, "name": names.get(key, key), "term": terms.get(key, "swing"), "says": SAYS.get(key, ""), "rules": RULES.get(key, []),
            "value": value, "change": 100 * (value / start - 1), "nifty": 100 * (nifty / start - 1) if nifty else None,
            "trades": len(trades), "wins": sum(t[7] > 0 for t in trades), "charges": charges or None,
            "open": len(holdings), "curve": curve, "holdings": holdings,
            "closed": [dict(zip("symbol entry_day exit_day qty entry exit why pnl".split(), t)) for t in trades[-50:]],
            "test": tested["results"].get(key) or STUDIED.get(key), "earlier": EARLIER.get(key),
        })
    return {"rows": rows, "tested": tested["made"]}
