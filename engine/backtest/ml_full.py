"""The fuller machine learning study: every factor we hold enough history for, and a model that tunes itself on the past.

It takes the factors of `ml.py` and adds the ones below. The factor list, the model and the pass rule were written in
docs/DECISIONS.md before the first study's result was seen. Nothing trades on it.

Run on a copy of the database: uv run python -m engine.backtest.ml_full copy.duckdb report.txt
"""

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from engine import config as settings
from engine.backtest import ml, report
from engine.backtest.candidates import MONTHLY, rotate
from engine.features import indicators as ind
from engine.ingest.candles import IST
from engine.ingest.store import Store
from engine.strategies import daily, lines

SENSITIVE = ("brent", "dollar_index", "sp500", "us_10y_yield", "usd_inr")
WINDOW, PEERS, AHEAD = 250, 5, 20


def own_table(s: dict, nifty: pd.Series) -> pd.DataFrame:
    """More price and volume factors for one stock, each day using that day and earlier only."""
    index = pd.Index(s["date"])
    h, c, v = (pd.Series(s[k], index=index, dtype=float) for k in ("high", "close", "volume"))
    day, market = c.pct_change(), nifty.reindex(index, method="ffill").pct_change()
    place = pd.Series(np.arange(len(c), dtype=float), index=index)
    out = {}
    moved = c / c.shift(126) - 1
    out["smooth_rise_126"] = np.sign(moved) * ((day > 0).rolling(126).mean() - (day < 0).rolling(126).mean())
    out["straight_line_90"] = np.log(c).rolling(90).corr(place)
    out["biggest_day_share_126"] = day.abs().rolling(126).max() / day.abs().rolling(126).sum().replace(0, np.nan)
    beta = day.rolling(126, min_periods=60).cov(market) / market.rolling(126, min_periods=60).var()
    own = day - beta * market
    out["own_momentum"] = own.shift(21).rolling(210, min_periods=120).sum() / own.rolling(210, min_periods=120).std()
    out["years_2_to_3"] = c.shift(252) / c.shift(756) - 1
    usual = v.rolling(60, min_periods=30).median().replace(0, np.nan)
    through = c > h.shift(1).rolling(55).max()
    fresh = through & ~through.shift(1, fill_value=False)
    out["breakout_age"] = (place - place.where(fresh).ffill()).clip(upper=120)
    out["breakout_volume"] = (v / usual).where(fresh).ffill(limit=120)
    # the busiest day of the quarter is often the results day: how did the price answer, and how long ago?
    busy = (v / usual).fillna(0)
    ago = 62 - busy.rolling(63).apply(np.argmax, raw=True)
    at = (place - ago).to_numpy()
    answer = (day - market).to_numpy()
    out["busiest_day_move"] = pd.Series([answer[int(k)] if k == k else np.nan for k in at], index=index)
    out["busiest_day_age"] = ago
    return pd.DataFrame(out, index=index).replace([np.inf, -np.inf], np.nan)


def season(days: np.ndarray, close: np.ndarray, nifty: np.ndarray, i: int, least: int) -> float:
    """Average lead over the Nifty in the 20 sessions after this date in earlier years."""
    found = []
    for back in range(1, 11):
        wanted = days[i] - np.timedelta64(round(365.25 * back), "D")
        if wanted < days[0]:
            break
        j = int(np.searchsorted(days, wanted))
        if j + AHEAD < i and close[j] and nifty[j]:
            found.append((close[j + AHEAD] / close[j]) - (nifty[j + AHEAD] / nifty[j]))
    return float(np.mean(found)) if len(found) >= least else np.nan


def level_factors(s: dict, i: int, config: dict) -> dict:
    """The next level above, in daily ranges, and how often the price has already been near it."""
    start = max(0, i - 299)
    high, low, close = (s[k][start:i + 1] for k in ("high", "low", "close"))
    atr = ind.atr_all(high, low, close)[-1] if len(close) > 30 else None
    blank = {"next_level": np.nan, "level_tests": np.nan, "levels_near": np.nan}
    if not atr:
        return blank
    found = lines.above(high, low, close, len(close) - 1, atr, config)
    if not found:
        return blank | {"levels_near": 0}
    level = found[0][1]
    near = [abs(x - level) <= 0.5 * atr for x in high[-WINDOW:-1]]
    return {"next_level": (level - close[-1]) / atr, "levels_near": len(found),
            "level_tests": sum(a and not b for a, b in zip(near, [False, *near]))}       # visits, not days


def expiry(year: int, month: int, rules: dict) -> date:
    """The month's last Thursday, or last Tuesday from September 2025. A holiday moves the real one a day earlier."""
    last = (date(year, month, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    weekday = 1 if last >= date.fromisoformat(str(rules["expiry_tuesday_from"])) else 3
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def event_factors(day: date, sessions: dict, rules: dict) -> dict:
    """Days to events whose dates are public well before. Beyond 30 days they count as far away."""
    due = expiry(day.year, day.month, rules)
    if due < day:
        due = expiry(day.year + day.month // 12, day.month % 12 + 1, rules)
    out = {"days_to_expiry": (due - day).days, "session_of_month": sessions[day]}
    for name in ("budget", "election_result", "diwali"):
        dates = [date.fromisoformat(str(d)) for d in rules["events"][name]]
        out[f"days_to_{name}"] = min((d - day).days for d in [*(x for x in dates if x >= day), day + timedelta(days=31)])
        out[f"days_to_{name}"] = min(out[f"days_to_{name}"], 31)
        out[f"days_since_{name}"] = min([(day - d).days for d in dates if d < day] + [31])
    return out


def together(past: np.ndarray, market: np.ndarray, world: np.ndarray, push: np.ndarray, r5: np.ndarray, r21: np.ndarray) -> dict:
    """What each stock's closest companions did, and how it usually answers oil, the dollar and so on.

    `past`: daily changes, one column a stock, with the market's part taken out below. All end on the decision day.
    """
    enough = np.isfinite(past).sum(axis=0) >= 0.8 * len(past)
    x = np.nan_to_num(past - np.nanmean(np.where(np.isfinite(past), past, np.nan), axis=0))
    m = market - market.mean()
    x = x - np.outer(m, x.T @ m / max(m @ m, 1e-12))
    size = np.sqrt((x * x).sum(axis=0))
    x = x / np.where(size > 0, size, 1)
    links = x.T @ x
    np.fill_diagonal(links, -np.inf)
    links[:, ~enough] = -np.inf
    out = {}
    if enough.sum() > PEERS:
        best = np.argpartition(-links, PEERS, axis=1)[:, :PEERS]
        with np.errstate(all="ignore"):
            out["companions_5"] = np.nanmean(r5[best], axis=1) - r5
            out["companions_21"] = np.nanmean(r21[best], axis=1) - r21
        out["companion_strength"] = np.take_along_axis(links, best, 1).mean(axis=1)
    else:
        out = {k: np.full(len(r5), np.nan) for k in ("companions_5", "companions_21", "companion_strength")}
    w = np.nan_to_num(world - np.nanmean(world, axis=0))
    w = w / np.where((s := np.sqrt((w * w).sum(axis=0))) > 0, s, 1)
    answers = x.T @ w
    for k, name in enumerate(SENSITIVE):
        out[f"answers_{name}"] = answers[:, k]
    out["world_push"] = answers @ np.nan_to_num(push)
    return {k: np.where(enough, v, np.nan) for k, v in out.items()}


def extend(table: pd.DataFrame, data: dict, benchmark: dict, world: dict, sectors: dict, config: dict, say=print):
    """(table with the added factors, {group: columns})."""
    rules = config["strategies"]["ml_full"]
    days = benchmark["date"]
    at = {d: n for n, d in enumerate(days)}
    nifty = pd.Series(benchmark["close"], index=days, dtype=float)
    symbols = sorted(table["symbol"].unique())
    closes = pd.DataFrame({s: pd.Series(data[s]["close"], index=data[s]["date"], dtype="float32") for s in symbols}).reindex(days)
    values = closes.to_numpy(np.float32)
    column = {s: n for n, s in enumerate(symbols)}
    with np.errstate(all="ignore"):
        change = values[1:] / values[:-1] - 1
    change = np.vstack([np.full((1, len(symbols)), np.nan, np.float32), change])
    market = nifty.pct_change().fillna(0).to_numpy()
    outside = []
    for name in SENSITIVE:          # by the day each value was published, so a US close counts from the next Indian day
        rows = dict(world.get(name, []))
        series = pd.Series(rows, dtype=float).sort_index() if rows else pd.Series(dtype=float, index=pd.Index([], dtype=object))
        outside.append(series.reindex(sorted(set(series.index) | set(days))).ffill().reindex(days).to_numpy(float))
    outside = np.column_stack(outside)
    with np.errstate(all="ignore"):
        daily_world = np.vstack([np.full((1, len(SENSITIVE)), np.nan), outside[1:] / outside[:-1] - 1])
    sessions, n = {}, 0
    for a, b in zip([None, *days], days):
        n = 1 if a is None or a.month != b.month else n + 1
        sessions[b] = n
    own, places, aligned, parts = {}, {}, {}, []
    for count, (day, group) in enumerate(table.groupby("day", sort=True)):
        t, names = at[day], list(group["symbol"])
        cols = np.array([column[s] for s in names])
        from_, rows = max(1, t - WINDOW + 1), []
        for symbol in names:
            if symbol not in own:
                own[symbol] = own_table(data[symbol], nifty)
                places[symbol] = {d: k for k, d in enumerate(data[symbol]["date"])}
                aligned[symbol] = (np.array(data[symbol]["date"], "datetime64[D]"), np.array(data[symbol]["close"], float),
                                   nifty.reindex(data[symbol]["date"], method="ffill").to_numpy())
            i = places[symbol][day]
            rows.append(own[symbol].iloc[i].to_dict() | level_factors(data[symbol], i, config)
                        | {"own_season": season(*aligned[symbol], i, rules["least_years"])})
        frame = pd.DataFrame(rows, index=group.index)
        with np.errstate(all="ignore"):
            back = lambda k: values[t, cols] / values[max(0, t - k), cols] - 1
            r5, r21 = back(5), back(21)
            swing = np.nanstd(daily_world[from_:t + 1], axis=0) * 21 ** 0.5
            push = (outside[t] / outside[max(0, t - 21)] - 1) / np.where(swing > 0, swing, np.nan)
        for name, found in together(change[from_:t + 1][:, cols], market[from_:t + 1], daily_world[from_:t + 1], push, r5, r21).items():
            frame[name] = found
        where = group["symbol"].map(lambda s: sectors.get(s) or "unknown")
        frame["sector_season"] = frame["own_season"].groupby(where).transform("median")
        frame["spread_21"], frame["move_as_one"] = float(np.nanstd(r21)), moving_as_one(change[max(1, t - 62):t + 1][:, cols])
        with np.errstate(all="ignore"):
            top = np.nanmax(values[max(0, t - 251):t + 1][:, cols], axis=0)
        frame["share_at_year_high"] = float(np.nanmean(values[t, cols] >= 0.98 * top))
        for name, value in event_factors(day, sessions, rules).items():
            frame[name] = value
        parts.append(frame)
        if not count % 50:
            say(f"  added factors: {count} days")
    extra = pd.concat(parts)
    groups = {"more price and volume": list(next(iter(own.values())).columns),
              "pause levels": ["next_level", "level_tests", "levels_near"], "own season": ["own_season", "sector_season"],
              "related stocks": ["companions_5", "companions_21", "companion_strength"],
              "answers to the world": [*(f"answers_{n}" for n in SENSITIVE), "world_push"],
              "more market": ["spread_21", "move_as_one", "share_at_year_high"],
              "events": [c for c in extra.columns if c.startswith(("days_to_", "days_since_", "session_of"))]}
    ranked = [c for g in ("more price and volume", "pause levels", "own season", "related stocks", "answers to the world") for c in groups[g]]
    extra[ranked] = extra.groupby(table.loc[extra.index, "day"])[ranked].rank(pct=True) - 0.5
    return table.join(extra), groups


def moving_as_one(change: np.ndarray) -> float:
    """1 when all stocks move together, near 0 when each goes its own way."""
    with np.errstate(all="ignore"):
        each = np.nanmean(np.nanvar(change, axis=0))
        return float(np.nanvar(np.nanmean(change, axis=1)) / each) if each else float("nan")


def skill(days: np.ndarray, predicted: np.ndarray, target: np.ndarray) -> float:
    frame = pd.DataFrame({"d": days, "p": predicted, "t": target}).dropna()
    found = [g["p"].rank().corr(g["t"].rank()) for _, g in frame.groupby("d") if len(g) > 2]
    return float(np.nanmean(found)) if found else float("nan")


def trees(setting: dict, rules: dict, x, y, ages, seeds: int):
    """Boosted trees averaged over a few seeds. `ages`: years before the year being predicted."""
    weight = 0.5 ** (ages / setting["half_life_years"]) if setting.get("half_life_years") else None
    shape = {k: v for k, v in setting.items() if k != "half_life_years"}
    fitted = [HistGradientBoostingRegressor(early_stopping=False, random_state=n, **rules["trees"], **shape).fit(x, y, sample_weight=weight)
              for n in range(seeds)]
    return lambda z: np.mean([m.predict(z) for m in fitted], axis=0)


def straight(rules: dict, x, y):
    middle, spread = np.nan_to_num(np.nanmean(x, axis=0)), np.nan_to_num(np.nanstd(x, axis=0))
    spread[spread == 0] = 1
    clean = lambda z: np.nan_to_num((z - middle) / spread)
    columns = ml.kept_columns(clean(x), rules["drop_alike_above"])
    model = Ridge(alpha=rules["ridge_alpha"]).fit(clean(x)[:, columns], y)
    return lambda z: model.predict(clean(z)[:, columns])


def blend(setting: dict, rules: dict, x, y, ages):
    """Trees and a straight-line model, each put on the same scale, added together."""
    both = [trees(setting, rules, x, y, ages, rules["seeds"]), straight(rules, x, y)]
    scales = [max(float(np.std(f(x))), 1e-12) for f in both]
    return lambda z: sum(f(z) / s for f, s in zip(both, scales))


def walk(table: pd.DataFrame, names: list, years: list, rules: dict, chosen: dict | None = None, say=print):
    """(prediction for each row, {year: setting}, [(model, rows, inputs)]). Each year uses only what had finished before it."""
    x, y = table[names].to_numpy(np.float32), table["target"].to_numpy(float)
    day = np.array(table["day"].tolist(), dtype="datetime64[D]")
    ends = pd.to_datetime(table["ends"]).to_numpy().astype("datetime64[D]")
    cut = lambda year: np.datetime64(date(year, 1, 1))
    predicted, settings_, kept = np.full(len(table), np.nan), {}, []
    for year in years:
        known = lambda limit: ~np.isnat(ends) & (ends < limit) & np.isfinite(y)
        past, now = known(cut(year)), (day >= cut(year)) & (day < cut(year + 1))
        if not past.any() or not now.any():
            continue
        ages = lambda rows, limit: (limit - day[rows]).astype(float) / 365.25
        setting = (chosen or {}).get(year)
        if setting is None:
            setting = rules["settings"][0]
            earlier = known(cut(year - rules["check_years"]))
            check = past & (day >= cut(year - rules["check_years"]))
            if earlier.sum() >= rules["least_cases_to_choose"] and check.any():
                scores = [skill(day[check], trees(s, rules, x[earlier], y[earlier], ages(earlier, cut(year - rules["check_years"])), 1)(x[check]),
                                y[check]) for s in rules["settings"]]
                setting = rules["settings"][int(np.nanargmax(scores))]
        settings_[year] = setting
        model = blend(setting, rules, x[past], y[past], ages(past, cut(year)))
        predicted[now] = model(x[now])
        kept.append((model, now, x[now]))
        say(f"  {year}: {past.sum():,} past cases, setting {setting}")
    return predicted, settings_, kept


def what_mattered(table, groups: dict, names: list, kept: list, predicted, days: set) -> dict:
    rng, base, out = np.random.default_rng(1), ml.rank_skill(table, predicted, days), {}
    for group, columns in groups.items():
        at, shuffled = [names.index(c) for c in columns], predicted.copy()
        for model, now, seen in kept:
            mixed = seen.copy()
            mixed[:, at] = mixed[rng.permutation(len(mixed))][:, at]
            shuffled[now] = model(mixed)
        out[group] = base - ml.rank_skill(table, shuffled, days)
    return out


def test(store: Store, config: dict, now: datetime, say=print, keep: Path | None = None) -> list[str]:
    data, benchmark, vix, world = report.load(store, config, now)
    data = daily.unbroken(data, config["data"]["broken_series_rise_pct"])
    sectors = dict(store.query("select symbol, arg_max(sector, published_at) from sectors group by symbol"))
    halves = [[date.fromisoformat(str(d)) for d in h] for h in config["strategies"]["test"]["halves"]]
    days = [d for d in benchmark["date"] if d >= halves[0][0]]
    market = daily.Market(data, benchmark, config, days)
    if keep and keep.exists():
        table, names, groups = pd.read_pickle(keep)        # made by this study a moment ago, after a crash
    else:
        say("Working out the first study's factors")
        table, names, groups = ml.build(data, benchmark, vix, world, sectors, market, config, say)
        say("Working out the added factors")
        table, added = extend(table, data, benchmark, world, sectors, config, say)
        groups = groups | added
        names = [*names, *(c for g in added.values() for c in g)]
        if keep:
            pd.to_pickle((table, names, groups), keep)
    first = [c for g in ml.GROUPS for c in groups[g]]
    years, rules = sorted({d.year for d in days}), config["strategies"]["ml_full"]
    spans = [[d for d in days if a <= d <= b] for a, b in halves]
    labels = [f"{s[0].year}-{s[-1].year}" for s in spans]
    ends = [set(ml.month_ends(benchmark["date"])) & set(s) for s in spans]
    pool = daily.pool_curve(market, days)
    lines_ = [f"Fuller machine learning ranking: {len(names)} factors ({len(names) - len(first)} added), {len(table):,} cases. "
              "Each year predicted from earlier years only.",
              "After costs and slippage. Delisted companies are missing, which flatters every line."]
    lines_ += ml.explore(table, names, halves[1][0], rules["drop_alike_above"])
    momentum = {f: daily.judge(rotate("momentum", MONTHLY["momentum_filtered" if f else "momentum"], market, days, config),
                               pool, benchmark, config) for f in (False, True)}
    for filtered, result in momentum.items():
        lines_.append(f"Plain momentum{' with the market switch' if filtered else ''}\n    {daily.describe(result)}")
    say("Training on every factor")
    predicted, chosen, kept = walk(table, names, years, rules, say=say)
    say("Training again on the first study's factors only, to see what the added ones are worth")
    before, _, _ = walk(table, first, years, rules, chosen, say)
    for label, values in (("every factor", predicted), ("the first study's factors only", before)):
        lines_.append(f"Rank skill with {label}: " + ", ".join(f"{n} {ml.rank_skill(table, values, e):+.3f}" for n, e in zip(labels, ends)))
    lines_.append("Settings chosen on past years: " + ", ".join(f"{y} no. {rules['settings'].index(s) + 1}" for y, s in chosen.items()))
    by_day: dict = {}
    for day, symbol, p in zip(table["day"], table["symbol"], predicted):
        if not np.isnan(p):
            by_day.setdefault(day, []).append((p, symbol))
    rank = lambda kind, m, day: [s for _, s in sorted(by_day.get(day, []), reverse=True)]
    for filtered in (False, True):
        result = daily.judge(rotate("momentum", {"hold": rules["hold"], "keep": rules["keep"], "filtered": filtered},
                                    market, days, config, rank=rank), pool, benchmark, config)
        base = momentum[filtered]
        better = len(result["halves"]) == len(spans) and all(a["per_year"] > b["per_year"] for a, b in zip(result["halves"], base["halves"]))
        lines_.append(f"Fuller model{' with the market switch' if filtered else ''}: {'PASSES' if result['passes'] and better else 'does not pass'} "
                      f"({'beats' if better else 'does not beat'} plain momentum in both periods)\n    {daily.describe(result)}")
        say(lines_[-1])
    for n, e in zip(labels, ends):
        found = what_mattered(table, groups, names, kept, predicted, e)
        lines_.append(f"What mattered {n} (skill lost when shuffled): "
                      + ", ".join(f"{g} {v:+.3f}" for g, v in sorted(found.items(), key=lambda kv: -kv[1])))
    return lines_


def main(database: str, out: str) -> None:
    store, config, now = Store(database), settings.load(), datetime.now(IST)
    keep = Path(database).with_suffix(".factors.pkl")
    text = test(store, config, now, lambda line: print(line, flush=True), keep)
    Path(out).write_text("\n".join(text), encoding="utf-8")
    keep.unlink(missing_ok=True)


if __name__ == "__main__":
    main(*sys.argv[1:3])
