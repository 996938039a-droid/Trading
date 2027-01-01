"""Can a machine learning model rank stocks better than the fixed points or plain momentum? A study only.

Each year is predicted by a model trained only on earlier years, then traded with costs. The factors,
models and pass rule are in docs/DECISIONS.md and config/strategies.yaml (`ml:`), written first.

Run on a copy of the database: uv run python -m engine.backtest.ml copy.duckdb report.txt
"""

import sys
from bisect import bisect_right
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from engine import config as settings
from engine import learn
from engine.backtest import report
from engine.backtest.candidates import MONTHLY, rotate
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily, verdict

GROUPS = ("price and volume", "patterns", "sector", "market", "world", "calendar")


def price_table(s: dict, nifty: pd.Series) -> pd.DataFrame:
    """Every price and volume factor for one stock, each day using that day and earlier only."""
    index = pd.Index(s["date"])
    o, h, l, c, v = (pd.Series(s[k], index=index, dtype=float) for k in ("open", "high", "low", "close", "volume"))
    day = c.pct_change()
    out = {f"return_{n}": c / c.shift(n) - 1 for n in (5, 21, 63, 126, 252)}
    out["momentum_12_1"] = c.shift(21) / c.shift(252) - 1
    out["swing_21"], out["swing_126"] = day.rolling(21).std(), day.rolling(126).std()
    out["best_day_21"] = day.rolling(21).max()
    out["from_year_high"] = c / h.rolling(252, min_periods=60).max() - 1
    out["from_year_low"] = c / l.rolling(252, min_periods=60).min() - 1
    for n in (20, 50, 200):
        out[f"over_average_{n}"] = c / c.rolling(n).mean() - 1
    out["band_position"] = (c - c.rolling(20).mean()) / c.rolling(20).std(ddof=0)
    up, down = day.clip(lower=0).rolling(14).mean(), (-day.clip(upper=0)).rolling(14).mean()
    out["rsi_14"] = up / (up + down)
    before = c.shift(1)
    span = pd.concat([h - l, (h - before).abs(), (l - before).abs()], axis=1).max(axis=1)
    out["daily_range"] = span.rolling(14).mean() / c
    out["gap_5"] = (o / before - 1).rolling(5).mean()
    out["close_in_range"] = ((c - l) / (h - l).replace(0, np.nan)).rolling(5).mean()
    out["volume_rise"] = v.rolling(5).mean() / v.rolling(60).mean()
    out["traded_value"] = np.log((c * v).rolling(126, min_periods=40).median().clip(lower=1))
    out["against_nifty_63"] = out["return_63"] - (nifty / nifty.shift(63) - 1).reindex(index, method="ffill")
    out |= indicators(o, h, l, c, v, span, day, nifty.reindex(index, method="ffill").pct_change())
    return pd.DataFrame(out, index=index).replace([np.inf, -np.inf], np.nan)


def indicators(o, h, l, c, v, span, day, market) -> dict:
    """The usual technical indicators, each as a ratio so that a dear and a cheap stock compare."""
    out = {}
    ema = lambda s, n: s.ewm(span=n, adjust=False, min_periods=n).mean()
    wilder = lambda s, n: s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    macd = ema(c, 12) - ema(c, 26)
    out["macd"], out["macd_histogram"] = macd / c, (macd - ema(macd, 9)) / c
    out["ema_12_over_26"] = ema(c, 12) / ema(c, 26) - 1
    rise, fall = h.diff(), -l.diff()
    plus = wilder(rise.where((rise > fall) & (rise > 0), 0.0), 14) / wilder(span, 14)
    minus = wilder(fall.where((fall > rise) & (fall > 0), 0.0), 14) / wilder(span, 14)
    out["plus_di"], out["minus_di"] = plus, minus
    out["adx"] = wilder((plus - minus).abs() / (plus + minus).replace(0, np.nan), 14)
    low, high = l.rolling(14).min(), h.rolling(14).max()
    stochastic = (c - low) / (high - low).replace(0, np.nan)          # Williams %R is the same figure turned over
    out["stochastic_k"], out["stochastic_d"] = stochastic, stochastic.rolling(3).mean()
    typical = (h + l + c) / 3
    mean = typical.rolling(20).mean()
    off = (typical - mean).abs().rolling(20).mean()
    out["cci_20"] = (typical - mean) / (0.015 * off.replace(0, np.nan))
    money = typical * v
    up, down = money.where(typical.diff() > 0, 0.0).rolling(14).sum(), money.where(typical.diff() < 0, 0.0).rolling(14).sum()
    out["money_flow_14"] = up / (up + down).replace(0, np.nan)
    inside = ((c - l) - (h - c)) / (h - l).replace(0, np.nan)
    out["chaikin_money_flow"] = (inside.fillna(0) * v).rolling(20).sum() / v.rolling(20).sum().replace(0, np.nan)
    signed_volume = (np.sign(day).fillna(0) * v)
    out["on_balance_volume_21"] = signed_volume.rolling(21).sum() / v.rolling(21).sum().replace(0, np.nan)
    for n in (25,):
        since_high = h.rolling(n + 1).apply(np.argmax, raw=True)
        since_low = l.rolling(n + 1).apply(np.argmin, raw=True)
        out["aroon_up"], out["aroon_down"] = since_high / n, since_low / n
    for n in (20, 55):
        bottom, top = l.rolling(n).min(), h.rolling(n).max()
        out[f"channel_position_{n}"] = (c - bottom) / (top - bottom).replace(0, np.nan)
    out["band_width"] = 4 * c.rolling(20).std(ddof=0) / c.rolling(20).mean()
    out["band_squeeze"] = out["band_width"] / out["band_width"].rolling(120, min_periods=40).min() - 1
    out["keltner_position"] = (c - ema(c, 20)) / wilder(span, 14)
    for name, n in (("tenkan", 9), ("kijun", 26)):
        out[f"over_{name}"] = c / ((h.rolling(n).max() + l.rolling(n).min()) / 2) - 1
    out["over_volume_price_20"] = c / (money.rolling(20).sum() / v.rolling(20).sum().replace(0, np.nan)) - 1
    together = day.rolling(126, min_periods=60).cov(market)
    out["beta_126"] = together / market.rolling(126, min_periods=60).var()
    out["moves_with_nifty_126"] = day.rolling(126, min_periods=60).corr(market)
    out["own_swing_126"] = (day - out["beta_126"] * market).rolling(126, min_periods=60).std()
    out["daily_range_swing_21"] = np.sqrt((np.log(h / l) ** 2).rolling(21).mean() / (4 * np.log(2)))
    out["lopsided_63"] = day.rolling(63).skew()
    out["up_days_21"] = (day > 0).astype(float).rolling(21).mean()
    out["thin_trading_21"] = (day.abs() / (c * v).replace(0, np.nan)).rolling(21).mean()
    return out


def kept_columns(values: np.ndarray, limit: float) -> list[int]:
    """Columns to keep so that no two move together more than `limit`: the first of each such set stays."""
    found = np.abs(np.nan_to_num(np.corrcoef(np.nan_to_num(values), rowvar=False)))
    kept: list[int] = []
    for i in range(values.shape[1]):
        if all(found[i, j] < limit for j in kept):
            kept.append(i)
    return kept


def explore(table: pd.DataFrame, names: list, before: date, limit: float) -> list[str]:
    """A look at the factors on the earlier years only. It chooses nothing."""
    past = table[table["day"].map(lambda d: d < before)]
    if len(past) < 100:
        return []
    values = past[names].to_numpy(np.float32)
    target = past["target"]
    links = {n: past[n].rank().corr(target) for n in names if past[n].nunique() > 1}
    best = sorted(((n, v) for n, v in links.items() if not np.isnan(v)), key=lambda kv: -abs(kv[1]))
    together = np.abs(np.nan_to_num(np.corrcoef(np.nan_to_num(values), rowvar=False)))
    pairs = [(names[i], names[j], together[i, j]) for i in range(len(names)) for j in range(i + 1, len(names))
             if together[i, j] >= limit]
    gaps = past[names].isna().mean()
    return [f"A look at the factors, on years before {before.year} only ({len(past):,} cases):",
            "    strongest links with what came next (0 is none): " + ", ".join(f"{n} {v:+.3f}" for n, v in best[:15]),
            f"    {len(pairs)} pairs move together at {limit} or more: "
            + ", ".join(f"{a}~{b} {v:.2f}" for a, b, v in sorted(pairs, key=lambda p: -p[2])[:40]),
            "    most often missing: " + ", ".join(f"{n} {v:.0%}" for n, v in gaps.sort_values(ascending=False).head(5).items()), ""]


def pattern_factors(data: dict, symbol: str, i: int, nifty: list, config: dict) -> dict:
    b = data[symbol]
    rows = [list(r) for r in zip(*(b[k][max(0, i - 649):i + 1] for k in ("date", "open", "high", "low", "close", "volume")))]
    points = verdict.read(rows, b["date"][i], nifty, config)
    tags = set(learn.tags(points))
    lean = lambda name: sum(p for p, text in points if text.startswith(name))
    return {"daily_pattern": lean("Daily pattern"), "weekly_pattern": lean("Weekly pattern"),
            "candle_lean": ("candles_up" in tags) - ("candles_down" in tags),
            "points": sum(p for p, _ in points), "heavy_volume": verdict.volume_sign(rows, config["strategies"]["verdict"]["volume_times"])}


def market_table(benchmark: dict, vix: dict, world: dict, days: list) -> dict:
    """{day: factors the same for every stock}. World values count only once they were published."""
    nifty = pd.Series(benchmark["close"], index=benchmark["date"], dtype=float)
    fear = pd.Series(vix["close"], index=vix["date"], dtype=float)
    parts = {"nifty_5": nifty.pct_change(5), "nifty_21": nifty.pct_change(21), "nifty_63": nifty.pct_change(63),
             "nifty_over_200": nifty / nifty.rolling(200).mean() - 1, "nifty_swing": nifty.pct_change().rolling(21).std(),
             "vix": fear.reindex(nifty.index, method="ffill"),
             "vix_change_21": fear.pct_change(21).reindex(nifty.index, method="ffill")}
    table = pd.DataFrame(parts, index=nifty.index)
    known = {name: ([d for d, _ in rows], [v for _, v in rows]) for name, rows in world.items()}
    out = {}
    for day in days:
        found = table.loc[day].to_dict()
        for name, (dates, values) in sorted(known.items()):
            end = bisect_right(dates, day)
            for n in (1, 21):
                ok = end > n and (day - dates[end - 1]).days <= 10 and values[end - 1 - n]
                found[f"world_{name}_{n}"] = values[end - 1] / values[end - 1 - n] - 1 if ok else np.nan
        out[day] = found
    return out


def month_ends(days: list) -> list:
    return [a for a, b in zip(days, days[1:]) if a.month != b.month]


def build(data: dict, benchmark: dict, vix: dict, world: dict, sectors: dict, market, config: dict, say=print, also=()):
    """(one row per stock and sampled day, factor names, {group: columns})."""
    rules, days = config["strategies"]["ml"], benchmark["date"]
    first = next(i for i, d in enumerate(days) if d >= market.days[0])
    chosen = sorted(set(days[max(0, first - 750)::rules["every_sessions"]]) | set(month_ends(days)) | set(also))
    chosen = [d for d in chosen if d >= days[max(0, first - 750)]]
    # pools for the years before the first test year, which are only trained on
    earlier = daily.Market(data, benchmark, config, [d for d in days if d >= chosen[0]])
    shared = market_table(benchmark, vix, world, chosen)
    nifty_series = pd.Series(benchmark["close"], index=benchmark["date"], dtype=float)
    tables, rows = {}, []
    for n, day in enumerate(chosen):
        strength = earlier.strength(day)
        closes = benchmark["close"][:bisect_right(days, day)]
        found = []
        for symbol in strength:
            s = earlier.stocks[symbol]
            i = s.index.get(day)
            if i is None or i < 252:
                continue
            if symbol not in tables:
                tables[symbol] = price_table(data[symbol], nifty_series)
            hold = rules["hold_sessions"]
            ready = i + hold < len(s.close) and s.open[i + 1]
            found.append({"day": day, "symbol": symbol, "ends": s.date[i + hold] if ready else None,
                          "ahead": s.close[i + hold] / s.open[i + 1] - 1 if ready else np.nan,
                          **tables[symbol].iloc[i].to_dict(), **pattern_factors(data, symbol, i, closes, config),
                          "sector": sectors.get(symbol)})
        if found:
            frame = pd.DataFrame(found)
            sector = frame.groupby(frame["sector"].fillna("unknown"))[["return_21", "return_63"]].transform("median")
            frame["sector_21"], frame["sector_63"] = sector["return_21"], sector["return_63"]
            frame["against_sector_63"] = frame["return_63"] - frame["sector_63"]
            frame["share_above_average"] = float((frame["over_average_50"] > 0).mean())
            frame["share_up_21"] = float((frame["return_21"] > 0).mean())
            for name, value in shared[day].items():
                frame[name] = value
            frame["month"], frame["weekday"], frame["day_of_month"] = day.month, day.weekday(), day.day
            frame["results_season"] = int(day.month in (1, 2, 4, 5, 7, 8, 10, 11))
            rows.append(frame.drop(columns="sector"))
        if not n % 50:
            say(f"  factors: {n} of {len(chosen)} days")
    table = pd.concat(rows, ignore_index=True)
    market_names = [*next(iter(shared.values())), "share_above_average", "share_up_21"]
    groups = {"price and volume": list(next(iter(tables.values())).columns),
              "patterns": ["daily_pattern", "weekly_pattern", "candle_lean", "points", "heavy_volume"],
              "sector": ["sector_21", "sector_63", "against_sector_63"],
              "market": [x for x in market_names if not x.startswith("world_")],
              "world": [x for x in market_names if x.startswith("world_")],
              "calendar": ["month", "weekday", "day_of_month", "results_season"]}
    # where a stock stands among the others that day, not the raw figure
    stock = groups["price and volume"] + groups["sector"]
    table[stock] = table.groupby("day")[stock].rank(pct=True) - 0.5
    table["target"] = table.groupby("day")["ahead"].rank(pct=True) - 0.5
    names = [c for group in GROUPS for c in groups[group]]
    return table, names, groups


def models(config: dict) -> dict:
    rules = config["strategies"]["ml"]
    return {"trees": lambda: HistGradientBoostingRegressor(early_stopping=False, random_state=1, **rules["trees"]),
            "ridge": lambda: Ridge(alpha=rules["ridge_alpha"])}


def walk_forward(table: pd.DataFrame, names: list, make, years: list, plain: bool, say=print, limit: float = 0.9):
    """A prediction for every row of each year, from a model trained on what had finished before it."""
    predicted = np.full(len(table), np.nan)
    x = table[names].to_numpy(np.float32)
    kept = []
    for year in years:
        start = date(year, 1, 1)
        past = (table["ends"].map(lambda d: d is not None and not pd.isna(d) and d < start)).to_numpy()
        now = (table["day"].map(lambda d: d.year == year)).to_numpy()
        if not past.any() or not now.any():
            continue
        learnt, seen = x[past], x[now]
        if plain:      # ridge needs no gaps and one scale, both measured on the past only
            middle = np.nan_to_num(np.nanmean(learnt, axis=0))
            spread = np.nan_to_num(np.nanstd(learnt, axis=0))
            spread[spread == 0] = 1
            learnt, seen = (np.nan_to_num((a - middle) / spread) for a in (learnt, seen))
            # straight-line models are upset by factors that say the same thing; chosen from the past only
            columns = kept_columns(learnt, limit)
            say(f"  {year}: {len(columns)} of {learnt.shape[1]} factors kept")
            learnt, seen = learnt[:, columns], seen[:, columns]
        model = make().fit(learnt, table["target"].to_numpy()[past])
        predicted[now] = model.predict(seen)
        kept.append((model, now, seen, columns if plain else None))
        say(f"  {year}: trained on {past.sum():,} past cases")
    return predicted, kept


def rank_skill(table: pd.DataFrame, predicted: np.ndarray, days: set) -> float:
    """Average over month-ends of how well the predicted order matched the order that followed (0 is none)."""
    frame = table.assign(p=predicted).dropna(subset=["p", "ahead"])
    frame = frame[frame["day"].isin(days)]
    found = [g["p"].rank().corr(g["ahead"].rank()) for _, g in frame.groupby("day") if len(g) > 2]
    return float(np.nanmean(found)) if found else float("nan")


def what_mattered(table, groups: dict, names: list, kept: list, predicted: np.ndarray, days: set) -> dict:
    """Skill lost when one group of factors is shuffled: larger means it was used more."""
    rng, base, out = np.random.default_rng(1), rank_skill(table, predicted, days), {}
    for group, columns in groups.items():
        at = [names.index(c) for c in columns]
        shuffled = predicted.copy()
        for model, now, seen, columns in kept:
            mine = at if columns is None else [columns.index(a) for a in at if a in columns]
            mixed = seen.copy()
            mixed[:, mine] = mixed[rng.permutation(len(mixed))][:, mine]
            shuffled[now] = model.predict(mixed)
        out[group] = base - rank_skill(table, shuffled, days)
    return out


def test(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    data, benchmark, vix, world = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    sectors = dict(store.query("select symbol, arg_max(sector, published_at) from sectors group by symbol"))
    halves_rules = config["strategies"]["test"]["halves"]
    first = date.fromisoformat(halves_rules[0][0])
    days = [d for d in benchmark["date"] if d >= first]
    market = daily.Market(data, benchmark, config, days)
    say("Working out the factors (the slow part)")
    table, names, groups = build(data, benchmark, vix, world, sectors, market, config, say)
    years = sorted({d.year for d in days})
    spans = [[d for d in days if date.fromisoformat(a) <= d <= date.fromisoformat(b)] for a, b in halves_rules]
    labels = [f"{s[0].year}-{s[-1].year}" for s in spans]
    ends = [set(month_ends(benchmark["date"])) & set(s) for s in spans]
    pool = daily.pool_curve(market, days)
    rules = config["strategies"]["ml"]
    lines = [f"Machine learning ranking: {len(names)} factors, {len(table):,} cases. Each year predicted from earlier years only.",
             "After costs and slippage. Delisted companies are missing, which flatters every line."]

    def judged(rank, filtered):        # traded exactly as plain momentum is, with the model's order
        chosen = {"hold": rules["hold"], "keep": rules["keep"], "filtered": filtered}
        result = rotate("momentum", chosen, market, days, config, rank=rank)
        return daily.judge(result, pool, benchmark, config)

    momentum = {f: daily.judge(rotate("momentum", MONTHLY["momentum_filtered" if f else "momentum"], market, days, config),
                               pool, benchmark, config) for f in (False, True)}
    lines += explore(table, names, date.fromisoformat(halves_rules[1][0]), rules["drop_alike_above"])
    for filtered, result in momentum.items():
        lines.append(f"Plain momentum{' with the market switch' if filtered else ''}\n    {daily.describe(result)}")
    for label, make in models(config).items():
        say(f"Training: {label}")
        predicted, kept = walk_forward(table, names, make, years, label == "ridge", say, rules["drop_alike_above"])
        by_day: dict = {}
        for day, symbol, p in zip(table["day"], table["symbol"], predicted):
            if not np.isnan(p):
                by_day.setdefault(day, []).append((p, symbol))
        rank = lambda kind, m, day: [s for _, s in sorted(by_day.get(day, []), reverse=True)]
        title = "Boosted trees" if label == "trees" else "Ridge regression"
        lines.append(f"{title}: rank skill " + ", ".join(f"{n} {rank_skill(table, predicted, e):+.3f}" for n, e in zip(labels, ends)))
        for filtered in (False, True):
            result = judged(rank, filtered)
            base = momentum[filtered]
            better = len(result["halves"]) == len(spans) and all(a["per_year"] > b["per_year"]
                                                                  for a, b in zip(result["halves"], base["halves"]))
            lines.append(f"{title}{' with the market switch' if filtered else ''}: "
                         f"{'PASSES' if result['passes'] and better else 'does not pass'} "
                         f"({'beats' if better else 'does not beat'} plain momentum in both periods)\n    {daily.describe(result)}")
            say(lines[-1])
        for n, e in zip(labels, ends):
            found = what_mattered(table, groups, names, kept, predicted, e)
            lines.append(f"{title}, what mattered {n} (skill lost when shuffled): "
                         + ", ".join(f"{g} {v:+.3f}" for g, v in sorted(found.items(), key=lambda kv: -kv[1])))
    return lines


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    text = test(store, config, now, say=lambda line: print(line, flush=True))
    Path(out).write_text("\n".join(text), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
