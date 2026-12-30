"""Loads stored prices, runs the tests and writes a plain-language report."""

from datetime import date, datetime, timedelta

from engine.ingest.candles import IST
from engine.ingest.store import Store, utc

from . import signals, simulate

FIELDS = ("date", "open", "high", "low", "close", "volume")


def load(store: Store, config: dict, now: datetime):
    benchmark_name, vix_name = [s.split(":", 1)[1] for s in config["universe"]["indices"]]
    data: dict[str, dict] = {}
    since = date.fromisoformat(config["backtest"]["start"]) - timedelta(days=1200)  # room for averages
    cursor = store.db.execute(f"select symbol, {', '.join(FIELDS)} from candles_day where published_at <= ? "
                              "and date >= ? order by symbol, date", [utc(now), since])
    while rows := cursor.fetchmany(200_000):
        for symbol, *values in rows:
            series = data.get(symbol)
            if series is None:
                series = data[symbol] = {f: [] for f in FIELDS}
            for f, value in zip(FIELDS, values):
                series[f].append(value)
    empty = {f: [] for f in FIELDS}
    benchmark, vix = data.pop(benchmark_name, empty), data.pop(vix_name, empty)
    world: dict[str, list] = {}
    for series, known, value in store.query("select series, published_at, value from global_series "
                                            "where published_at <= ? order by series, date", utc(now)):
        world.setdefault(series, []).append(((known + timedelta(hours=5, minutes=30)).date(), value))
    return data, benchmark, vix, world


def benchmark_figures(benchmark: dict, days: list) -> dict:
    closes = dict(zip(benchmark["date"], benchmark["close"]))
    values = [closes[d] for d in days]
    peak, worst = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        worst = max(worst, 1 - v / peak)
    years = max((days[-1] - days[0]).days / 365.25, 1 / 365.25)
    return {"return_pct": 100 * (values[-1] / values[0] - 1),
            "per_year_pct": 100 * ((values[-1] / values[0]) ** (1 / years) - 1), "max_drawdown_pct": 100 * worst}


def walk_forward(data, days, picks, moods, config, min_score=None) -> list[dict]:
    """Choose stop and target on the previous years, then apply them to the next year."""
    grid = config["backtest"]["walk_forward"]
    choices = [{"stop_atr_multiple": s, "target_r": t} for s in grid["stop_atr_multiple"] for t in grid["target_r"]]
    out, span = [], grid["train_years"]
    for year in sorted({d.year for d in days}):
        train = [d for d in days if year - span <= d.year < year]
        check = [d for d in days if d.year == year]
        if len({d.year for d in train}) < span:
            continue
        best = max(choices, key=lambda p: simulate.measure(
            simulate.run(data, train, picks, moods, config, p, min_score=min_score))["return_pct"])
        chosen = simulate.measure(simulate.run(data, check, picks, moods, config, best, min_score=min_score))
        default = simulate.measure(simulate.run(data, check, picks, moods, config, min_score=min_score))
        out.append({"year": year, "params": best, "chosen": chosen["return_pct"], "default": default["return_pct"]})
    return out


def line(name: str, m: dict) -> str:
    return (f"{name:<34}{m['per_year_pct']:>+7.1f}%{m['return_pct']:>+9.0f}%{-m['max_drawdown_pct']:>+8.0f}%"
            + (f"{m['trades']:>8}{m['win_pct']:>6.0f}%{m['average_r']:>+7.2f}" if "trades" in m else ""))


def run(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    start = date.fromisoformat(config["backtest"]["start"])
    say("Loading prices")
    data, benchmark, vix, world = load(store, config, now)
    if len(benchmark["date"]) < 260:
        raise ValueError("not enough history; run: tr fetch allstocks")
    say(f"Working out past signals for {len(data)} stocks (several minutes)")
    picks, moods, pools = signals.candidates(data, benchmark, vix, world, config, start)
    days = [d for d in benchmark["date"] if d >= start]
    minimum = config["rules"]["signals"]["min_total_score"]
    say("Simulating")
    variants = [("Price filters only", None), (f"Filters and score of {minimum} or more", minimum)]
    held = sum(1 for b in data.values() if b["date"] and b["date"][0] < date(start.year, 1, 1))
    lines = [f"Swing backtest, {days[0]:%d %b %Y} to {days[-1]:%d %b %Y}. Made {now.astimezone(IST):%d %b %Y %H:%M}.",
             f"Stocks with history: {len(data)} ({held} already trading before {start.year}). "
             f"Config version {config['version']}.",
             "", f"{'':<34}{'a year':>8}{'total':>10}{'worst':>9}{'trades':>8}{'won':>7}{'avg R':>7}"]
    results = {}
    for name, score in variants:
        results[name] = simulate.run(data, days, picks, moods, config, min_score=score)
        lines.append(line(name, simulate.measure(results[name])))
    lines.append(line("Nifty 50 (price only)", benchmark_figures(benchmark, days)))
    for name, score in variants:
        stopped = simulate.run(data, days, picks, moods, config, halt=True, min_score=score)
        if stopped["halted_on"]:
            lines.append(f"{name}: the {config['rules']['desks']['swing']['halt']['drawdown_pct']}% drawdown halt would "
                         f"have stopped new trades on {stopped['halted_on']:%d %b %Y}, ending at "
                         f"{simulate.measure(stopped)['return_pct']:+.0f}% in total.")
    main = results[variants[1][0]]
    lines += ["", "Year by year (score version, and Nifty 50):"]
    for year in sorted({d.year for d in days}):
        inside = [(d, v) for d, v in main["curve"] if d.year == year]
        before = [v for d, v in main["curve"] if d.year < year]
        base = before[-1] if before else main["start"]
        nifty = benchmark_figures(benchmark, [d for d in days if d.year == year])["return_pct"]
        lines.append(f"  {year}: {100 * (inside[-1][1] / base - 1):+6.1f}%   Nifty {nifty:+6.1f}%   "
                     f"trades {sum(t['exit_day'].year == year for t in main['trades'])}")
    say("Walk-forward (choosing stop and target from earlier years)")
    steps = walk_forward(data, days, picks, moods, config, min_score=minimum)
    if steps:
        grown = {key: 1.0 for key in ("chosen", "default")}
        for step in steps:
            for key in grown:
                grown[key] *= 1 + step[key] / 100
        span = f"{steps[0]['year']} to {steps[-1]['year']}"
        lines += ["", f"Walk-forward, {span}: settings chosen from the {config['backtest']['walk_forward']['train_years']} "
                  f"years before each year gave {100 * (grown['chosen'] - 1):+.0f}% in total; "
                  f"the fixed default gave {100 * (grown['default'] - 1):+.0f}%."]
    lines += ["", "Read this before trusting any number:",
              "- Companies that were delisted are not in Kite's list, so past results look better than they were.",
              "- Only price and world data have history. News, flows, sector, company figures, ownership, economic",
              "  releases, vetoes and results dates are NOT tested. The live screen uses them; this test cannot.",
              "- The 25% sector limit is not applied. Prices are as Kite adjusts them today.",
              f"- Fills: next session's open, {config['backtest']['slippage_pct']}% slippage each side, Zerodha charges. "
              "No income tax. Nifty excludes dividends; so do the trades."]
    return lines
