"""What the chart showed when you fake bought, kept as it was.

For each of your filled buys this stores, once, the patterns readable from prices that existed at
that moment: daily candles up to the day before, and 5-minute candles of the day up to the buy.
Taken later than a few minutes after the buy, it is marked as reconstructed.
"""

import json
from datetime import datetime, time, timedelta, timezone

from engine.ingest import candles, instruments
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.intraday import runner
from engine.kite import KiteError
from engine.strategies import candles as candle_signals, levels, shapes

LATE = timedelta(minutes=5)
_TOKENS: dict = {}


def daily_view(store: Store, config: dict, symbol: str, day, forming: list | None = None) -> dict:
    """Daily candles before `day` and the patterns in them. `forming` adds that day's unfinished candle."""
    c = config["strategies"]["levels"]
    rows = store.query("select date, open, high, low, close, volume from candles_day where symbol = ? and date < ? "
                       "order by date desc limit ?", symbol, day, c["shapes"]["lookback_candles"])[::-1]
    rows += [(day, *forming)] if forming else []
    if len(rows) < 2:
        return {"bars": [], "shapes": [], "candles": []}
    days, opens, high, low, close = ([r[k] for r in rows] for k in (0, 1, 2, 3, 4))
    days = [str(d) for d in days]
    return {"bars": [[str(r[0]), *r[1:]] for r in rows],
            "shapes": shapes.read(days, high, low, close, levels.ind.atr_all(high, low, close)[-1], c["pivot"], c["shapes"]),
            "candles": candle_signals.read(days, opens, high, low, close, shapes.usual_range(high, low))}


def moment(made: datetime, trigger, bars: list[dict], opened: datetime) -> datetime:
    """When the buy happened: as asked, or for a waiting buy the first minute that reached its price."""
    start = max(made, opened)
    if trigger:
        entry, when = trigger
        for b in bars:
            if b["ts"] + timedelta(minutes=1) > start and (b["high"] >= entry if when == "above" else b["low"] <= entry):
                return max(b["ts"], start)
    return start


def take(store: Store, config: dict, client, now: datetime, say=print) -> bool:
    """Store a picture for every buy of yours that has none. True if any was added."""
    desk = config["paper"]["my_desk"]
    missing = store.query("select f.symbol, f.date, f.price, f.qty from paper_fills f where f.desk = ? and f.side = 'buy' "
                          "and not exists (select 1 from paper_snapshots s where s.symbol = f.symbol and s.day = f.date)", desk)
    added = False
    for symbol, day, price, qty in missing:
        opened = datetime.combine(day, time.fromisoformat(config["paper"]["market_opens_at"]), IST)
        try:
            if now.date() not in _TOKENS:
                _TOKENS[now.date()] = {s: r["instrument_token"] for s, r in instruments.all_nse(client).items()}
            until = min(now.astimezone(IST), datetime.combine(day, time(15, 30), IST))
            bars = candles.parse(client.candles(_TOKENS[now.date()][symbol], "minute", f"{day} 09:00:00",
                                                f"{until:%Y-%m-%d %H:%M}:00"))
        except (KiteError, KeyError) as error:
            say(f"  picture of the {symbol} buy not taken yet: {error}")
            continue
        request = store.query("select r.created_at, t.entry, t.trigger_when from paper_requests r left join paper_triggers t "
                              "on t.id = r.id where r.symbol = ? and r.side = 'buy' and r.status = 'filled' "
                              "and r.created_at < ? order by r.created_at desc limit 1", symbol,
                              datetime.combine(day + timedelta(days=1), time.min))
        made, entry, when = request[0] if request else (None, None, None)
        made = made.replace(tzinfo=timezone.utc).astimezone(IST) if made else opened
        at = moment(made, (entry, when) if entry else None, bars, opened)
        before = [b for b in bars if b["ts"] + timedelta(minutes=1) <= at]
        five = runner.five_minute(before)
        data = {"daily": daily_view(store, config, symbol, day),
                "minute": {"bars": five, "shapes": runner.today_shapes(config, five), "candles": runner.today_candles(five)},
                "reconstructed": now - at > LATE, "qty": qty}
        store.put("paper_snapshots", [{"symbol": symbol, "day": day, "bought_at": at.replace(tzinfo=None), "price": price,
                                       "data": json.dumps(data, default=str)}])
        added = True
    return added


def document(store: Store) -> dict:
    """{symbol: [newest first]} for the app. Times are India clock time."""
    out = {}
    for symbol, day, at, price, data in store.query("select symbol, day, bought_at, price, data from paper_snapshots order by bought_at desc"):
        if len(out.setdefault(symbol, [])) < 5:
            out[symbol].append({"day": str(day), "at": at.isoformat(), "price": price} | json.loads(data))
    return {"buys": out}
