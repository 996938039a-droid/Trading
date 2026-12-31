"""The market mood on every past day, worked out from data up to that day.

Breadth uses today's pool of stocks for past days too, which is a known limit.
"""

from engine.features import indicators as ind
from engine.ingest.store import Store

from . import regime


def build(store: Store, config: dict, cutoff) -> dict:
    """{date: mood} for every Nifty session with enough history."""
    nifty_name, vix_name = [s.split(":", 1)[1] for s in config["universe"]["indices"]]
    above = dict(store.query("""
        select date, 100.0 * count(*) filter (where close > average) / count(*) from (
            select date, close, avg(close) over w as average, count(*) over w as seen from candles_day
            where published_at <= ? and symbol in (select symbol from pools where pool = 'swing')
            window w as (partition by symbol order by date rows between 199 preceding and current row))
        where seen = 200 group by date""", cutoff))
    read = "select date, close from candles_day where symbol = ? and published_at <= ? order by date"
    nifty = store.query(read, nifty_name, cutoff)
    vix = store.query(read, vix_name, cutoff)
    days, closes = [d for d, _ in nifty], [c for _, c in nifty]
    sma_50, sma_200 = ind.sma_all(closes, 50), ind.sma_all(closes, 200)
    window = config["rules"]["signals"]["percentile_window_sessions"]
    vix_values = [v for _, v in vix]
    vix_pct = {d: ind.percentile(vix_values[max(0, i - window):i], vix_values[i], window) for i, (d, _) in enumerate(vix)}
    out = {}
    for i, day in enumerate(days):
        mood = regime.classify({
            "vix_percentile": vix_pct.get(day), "nifty_change_5d": None if i < 5 else 100 * (closes[i] / closes[i - 5] - 1),
            "nifty": closes[i], "sma_50": sma_50[i], "sma_200": sma_200[i], "breadth_above_200": above.get(day),
        }, config["rules"]["regime"])
        if mood:
            out[day] = mood
    return out
