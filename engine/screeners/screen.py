"""The swing and long-term screens: filters, vetoes, score and the reason for every answer."""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from engine.features import layers as ly
from engine.ingest.store import Store, utc
from engine.quality import health

from .market import Market

DESKS = ("swing", "long_term")


@dataclass
class Result:
    symbol: str
    desk: str
    status: str                      # signal, watch, rejected, vetoed or blocked
    reasons: list = field(default_factory=list)   # why it is not a signal
    passed: list = field(default_factory=list)
    unchecked: list = field(default_factory=list)
    total: float | None = None
    missing_weight: float | None = None
    plan: dict = field(default_factory=dict)
    facts: dict = field(default_factory=dict)
    layers: dict = field(default_factory=dict)
    total_without_news: float | None = None  # kept so the value of news can be tested later


def sessions_ahead(start, count: int, holidays: set):
    day = start
    while count:
        day += timedelta(days=1)
        if day.weekday() < 5 and str(day) not in holidays:
            count -= 1
    return day


def median_value(bars: dict, sessions: int = 126) -> float:
    values = sorted(c * v for c, v in zip(bars["close"][-sessions:], bars["volume"][-sessions:]))
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def swing_rules(x: dict, rules: dict) -> tuple[list, list]:
    """The swing filters on one stock's numbers. The live screen and the backtest both call this.

    `x`: median_value, close, low, volume, ema_20, sma_50, sma_200, strength_percentile,
    prior_high and prior_volume (over the breakout days before today).
    """
    passed, failed = [], []

    def test(ok, text):
        (passed if ok else failed).append(text)

    value = x["median_value"]
    test(value >= rules["min_median_value_traded_rs"], f"trades enough: median Rs {value / 1e7:,.1f} crore a day")
    if x["sma_200"] is None:
        failed.append("less than 200 days of prices")
        return passed, failed
    test(x["close"] > x["sma_50"] > x["sma_200"],
         f"uptrend: close {x['close']:,.2f} above 50-day {x['sma_50']:,.2f} above 200-day {x['sma_200']:,.2f}")
    top = rules["relative_strength_top_pct"]
    strength = x["strength_percentile"]
    test(strength is not None and strength >= 100 - top,
         f"3-month strength in the top {top}% (percentile {strength or 0:.0f})")
    days, multiple = rules["breakout"]["high_days"], rules["breakout"]["volume_multiple"]
    breakout = x["close"] > x["prior_high"] and x["volume"] >= multiple * x["prior_volume"]
    pullback = x["low"] <= x["ema_20"] < x["close"]
    test(breakout or pullback,
         f"{days}-day high on {multiple}x volume" if breakout else
         "pulled back to the 20-day EMA and closed above it" if pullback else
         f"neither a {days}-day high on {multiple}x volume nor a pullback to the 20-day EMA")
    return passed, failed


def swing_filters(market: Market, symbol: str, facts: dict) -> tuple[list, list]:
    """Returns (rules passed, rules failed)."""
    rules, b = market.rules["desks"]["swing"], market.bars[symbol]
    days = rules["breakout"]["high_days"]
    return swing_rules(facts | {
        "median_value": median_value(b), "low": b["low"][-1], "volume": b["volume"][-1],
        "prior_high": max(b["high"][-days - 1:-1], default=float("inf")),
        "prior_volume": sum(b["volume"][-days - 1:-1]) / days}, rules)


def long_term_filters(market: Market, symbol: str) -> tuple[list, list]:
    rules, row = market.rules["desks"]["long_term"], market.fundamentals_row(symbol)
    if row is None:
        return [], ["no recent company figures"]
    if row["gross_npa_pct"] is not None or row["capital_adequacy_pct"] is not None:
        return [], ["bank or lender: no approved long-term rules for banks yet"]
    passed, failed = [], []
    for name, key, ok in (
        ("ROCE", "roce_pct", lambda v: v >= rules["roce_pct_at_least"]),
        ("debt to equity", "debt_to_equity", lambda v: v <= rules["debt_to_equity_at_most"]),
        ("3-year sales growth", "sales_growth_3y_pct", lambda v: v >= rules["growth_3y_pct_at_least"]),
        ("3-year profit growth", "profit_growth_3y_pct", lambda v: v >= rules["growth_3y_pct_at_least"]),
        ("cash flow to profit", "cash_flow_to_profit", lambda v: v >= rules["cash_flow_to_profit_at_least"]),
        ("pledged shares", "pledge_pct", lambda v: v < rules["pledge_pct_under"]),
        ("valuation against its own 5 years", "pe_percentile_5y", lambda v: v <= rules["valuation_cheapest_pct_of_5y"]),
    ):
        value = row[key]
        if value is None:
            failed.append(f"{name}: not known")
        else:
            (passed if ok(value) else failed).append(f"{name} {value:g}")
    return passed, failed


def vetoes(market: Market, symbol: str, desk: str) -> tuple[list, list]:
    """Returns (vetoes hit, checks that have not been done)."""
    rules = market.rules["vetoes"]
    hit, unchecked = [], []
    since = market.cutoff - timedelta(days=rules["event_counts_for_days"])
    for kind, day in market.rows("select type, date from events where symbol = ? and published_at >= ? "
                                 "and published_at <= ?", symbol, since):
        if kind in rules["events"]:
            hit.append(f"{kind.replace('_', ' ')} ({day})")
    if not market.checked(symbol, "red_flags", rules["checked_within_days"]):
        unchecked.append("red flags and NSE surveillance list")
    if desk == "swing":
        sessions = market.rules["signals"]["results_blackout_sessions"]
        last = sessions_ahead(market.today, sessions, set(market.data["holidays"]))
        for (day,) in market.rows("select date from events where symbol = ? and type = 'results' and date between ? and ? "
                                  "and published_at <= ?", symbol, market.today, last):
            hit.append(f"results on {day}, within {sessions} sessions")
        if not market.checked(symbol, "results_date", rules["checked_within_days"]):
            unchecked.append("results date")
    return hit, unchecked


def evaluate(market: Market, symbol: str, desk: str, data_status: tuple) -> Result:
    status, message = data_status
    if status != "ok" or symbol not in market.bars:
        return Result(symbol, desk, "blocked", [f"data is {status}: {message or 'no data'}"])
    facts = market.facts(symbol)
    passed, failed = swing_filters(market, symbol, facts) if desk == "swing" else long_term_filters(market, symbol)
    hit, unchecked = vetoes(market, symbol, desk)
    layers = market.layers(symbol, facts)
    weights = {name: row[desk] for name, row in market.rules["weights_pct"].items()}
    total, lost = ly.total(layers, weights)
    without = ly.total({k: v for k, v in layers.items() if k != "news"}, {k: w for k, w in weights.items() if k != "news"})[0]
    result = Result(symbol, desk, "signal", passed=passed, unchecked=unchecked, total=total, missing_weight=lost,
                    facts=facts, total_without_news=without, layers={name: asdict(layer) | {"weight": weights[name]} for name, layer in layers.items()})
    if "large one-day move" in message:
        result.unchecked.append(message.split("; ")[-1])
    if desk == "swing" and facts["atr"]:
        rules = market.rules["desks"]["swing"]
        stop = facts["close"] - rules["stop_atr_multiple"] * facts["atr"]
        result.plan = {"entry_about": facts["close"], "stop": stop,
                       "target": facts["close"] + rules["target_r"] * (facts["close"] - stop)}
    if failed:
        result.status, result.reasons = "rejected", failed
        return result
    if hit:
        result.status, result.reasons = "vetoed", hit
        return result
    signals, mood = market.rules["signals"], market.shared()["regime"]
    if against := market.news().blocks(symbol):
        result.reasons.append(against)
    if mood is None:
        result.reasons.append("market mood could not be worked out")
    elif desk == "swing" and mood == "panic":
        result.reasons.append("panic market: no new trades")
    if lost > signals["max_missing_weight_pct"]:
        result.reasons.append(f"{lost:.0f}% of the score is missing (limit {signals['max_missing_weight_pct']}%)")
    if total is None or total < signals["min_total_score"]:
        result.reasons.append(f"score {total or 0:.1f} is below {signals['min_total_score']}")
    if result.reasons:
        result.status = "watch"
    return result


def prepare(store: Store, config: dict, desk: str, now: datetime, extra: list | None = None):
    """Run the health gate, then load the market as known now."""
    store.restamp_days(config["data"]["day_bar_known_next_day_at"])
    market = Market(store, config, now, pool=desk)
    if not market.pool:
        raise ValueError("no stock pools yet; run: tr fetch rank")
    indices = [market.benchmark, market.vix]
    symbols = market.pool + [s for s in (extra or []) if s not in market.pool]
    if unloaded := [s for s in symbols if s not in market.bars]:
        market.load(unloaded)
    checked = health.check(store, indices + symbols, "day", market.benchmark, config["data"]["health"], now,
                           no_jump_check=tuple(indices))
    return market, checked


def scan(store: Store, config: dict, desk: str, now: datetime) -> tuple[Market, list[Result]]:
    market, checked = prepare(store, config, desk, now)
    results = [evaluate(market, symbol, desk, checked[symbol]) for symbol in market.pool]
    order = {"signal": 0, "watch": 1, "vetoed": 2, "rejected": 3, "blocked": 4}
    results.sort(key=lambda r: (order[r.status], -(r.total or 0), r.symbol))
    day = market.today
    store.query("delete from scan_results where date = ? and desk = ?", day, desk)
    store.put("scan_results", [
        {"date": day, "desk": desk, "symbol": r.symbol, "status": r.status, "total": r.total,
         "missing_weight": r.missing_weight, "detail": json.dumps(asdict(r), default=str),
         "config_version": config["version"], "data_as_of": utc(now)} for r in results])
    return market, results
