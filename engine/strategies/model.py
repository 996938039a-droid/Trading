"""The fuller machine learning ranking, for one fake account. It did not pass the past test.

The ranking is made exactly as engine/backtest/ml_full.py tested it: trained on cases that had finished
before the ranking day's year, using only data up to that day. It takes about 40 minutes and a lot of
memory, so the result for a month is kept and reused.
"""

import json
from datetime import date, datetime
from pathlib import Path

import numpy as np

from engine.ingest.store import Store

CACHE = Path(__file__).resolve().parents[2] / "data" / "model_ranking.json"  # never committed


def saved(month_end: date) -> list[str] | None:
    try:
        found = json.loads(CACHE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return found["symbols"] if found.get("month_end") == str(month_end) else None


def ranking(store: Store, config: dict, now: datetime, month_end: date, say=print) -> list[str]:
    """Liquid stocks, best first, as the model saw them at the close of `month_end`."""
    if found := saved(month_end):
        return found
    say("  Ranking stocks with the machine learning model. This takes about 40 minutes.")
    order = compute(store, config, now, month_end, say)
    if order:
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps({"month_end": str(month_end), "made": str(now), "symbols": order}), encoding="utf-8")
    return order


def compute(store: Store, config: dict, now: datetime, month_end: date, say=print) -> list[str]:
    # imported here so that the morning run does not load these libraries on other days
    from engine.backtest import ml, ml_full, report
    from engine.strategies import daily

    data, benchmark, vix, world = report.load(store, config, now)

    def upto(series: dict) -> dict:
        n = sum(d <= month_end for d in series["date"])
        return {k: v[:n] for k, v in series.items()}

    data = {s: cut for s, bars in data.items() if (cut := upto(bars))["date"]}
    benchmark, vix = upto(benchmark), upto(vix)
    world = {k: [(d, v) for d, v in rows if d <= month_end] for k, rows in world.items()}
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    sectors = dict(store.query("select symbol, arg_max(sector, published_at) from sectors group by symbol"))
    first = date.fromisoformat(str(config["strategies"]["test"]["halves"][0][0]))
    market = daily.Market(data, benchmark, config, [d for d in benchmark["date"] if d >= first])
    table, names, _ = ml.build(data, benchmark, vix, world, sectors, market, config, say, also=[month_end])
    table, added = ml_full.extend(table, data, benchmark, world, sectors, config, say)
    names = [*names, *(c for group in added.values() for c in group)]
    predicted, _, _ = ml_full.walk(table, names, [month_end.year], config["strategies"]["ml_full"], say=say)
    today = (table["day"] == month_end).to_numpy() & np.isfinite(predicted)
    return [s for _, s in sorted(zip(predicted[today], table["symbol"].to_numpy()[today]), reverse=True)]


def latest_month_end(days: list, today: date) -> date | None:
    return max((d for d in days if (d.year, d.month) < (today.year, today.month)), default=None)
