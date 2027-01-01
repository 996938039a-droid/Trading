"""Which stocks have moved together, and which against each other, up to the last finished quarter.

Two readings. "Together" uses daily price changes as they are. "Opposite" first takes out the part that
follows the Nifty, because almost all shares rise and fall with the market and few truly move against it.
Each figure is worked out for each of the last 8 quarters, so a link that only held once shows up.
Nothing here feeds a score or an order.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd

QUARTERS = 8
LEAST_DAYS = 55      # priced days a stock needs in every quarter
LISTED, EACH = 60, 5
MOST_RISE = 0.4      # a bigger one-day change is taken as a data break


def last_quarter_end(today: date) -> date:
    return date(today.year, 3 * ((today.month - 1) // 3) + 1, 1) - timedelta(days=1)


def _corr(x: np.ndarray) -> np.ndarray:
    x = np.nan_to_num(x - np.nanmean(x, axis=0))      # a missing day counts as an ordinary one
    size = np.sqrt((x * x).sum(axis=0))
    x = x / np.where(size > 0, size, 1)
    return x.T @ x


def _less_market(x: np.ndarray, market: np.ndarray) -> np.ndarray:
    m = market - market.mean()
    filled = np.nan_to_num(x - np.nanmean(x, axis=0))
    beta = filled.T @ m / (m @ m)
    return x - np.outer(market, beta)


def find(closes: pd.DataFrame, benchmark: str, end: date) -> dict | None:
    """`closes`: one row a day, one column a stock, including the benchmark. None without 8 full quarters."""
    closes = closes[closes.index <= pd.Timestamp(end)].sort_index()
    if closes.empty or benchmark not in closes:
        return None
    returns = closes.pct_change(fill_method=None)
    returns = returns.where(returns.abs() <= MOST_RISE)
    periods = returns.index.to_period("Q")
    wanted = [pd.Period(end, "Q") - k for k in range(QUARTERS - 1, -1, -1)]
    blocks = [returns[periods == q] for q in wanted]
    if any(len(b) < LEAST_DAYS for b in blocks):
        return None
    names = [s for s in returns.columns if s != benchmark and all(b[s].notna().sum() >= LEAST_DAYS for b in blocks)]
    if len(names) < 3:
        return None
    raw, adjusted = [], []
    for b in blocks:
        x, m = b[names].to_numpy(float), np.nan_to_num(b[benchmark].to_numpy(float))
        raw.append(_corr(x))
        adjusted.append(_corr(_less_market(x, m)))
    raw, adjusted = np.stack(raw), np.stack(adjusted)
    whole = returns[periods.isin(wanted)][names].to_numpy(float)
    sign = np.sign(np.nan_to_num(whole))
    moved = (sign != 0).astype(float)
    same = (sign.T @ sign + moved.T @ moved) / 2 / np.maximum(moved.T @ moved, 1)   # share of days in the same direction
    middle_raw, middle_adjusted = np.median(raw, axis=0), np.median(adjusted, axis=0)
    upper = np.triu_indices(len(names), 1)

    def pair(i, j, cube, middle):
        values = cube[:, i, j]
        return {"a": names[i], "b": names[j], "typical": round(float(middle[i, j]), 2),
                "low": round(float(values.min()), 2), "high": round(float(values.max()), 2),
                "quarters": [round(float(v), 2) for v in values], "same_days_pct": round(float(100 * same[i, j])),
                "below_zero": int((values < 0).sum())}

    def top(cube, middle, sign_):
        order = np.argsort(-sign_ * middle[upper])[:LISTED]
        return [pair(upper[0][k], upper[1][k], cube, middle) for k in order]

    def held_up(cube, sign_):
        """Pick on the first 7 quarters, then see what those pairs did in the 8th."""
        chosen_on = np.median(cube[:-1], axis=0)[upper]
        order = np.argsort(-sign_ * chosen_on)[:50]
        return {"before": round(float(chosen_on[order].mean()), 2), "after": round(float(cube[-1][upper][order].mean()), 2)}

    by_stock = {}
    for i, name in enumerate(names):
        others = lambda middle, sign_: [[names[j], round(float(middle[i, j]), 2)]
                                        for j in np.argsort(-sign_ * middle[i]) if j != i][:EACH]
        by_stock[name] = {"with": others(middle_raw, 1), "against": others(middle_adjusted, -1)}
    return {"quarter_end": str(end), "from": str(blocks[0].index[0].date()), "to": str(blocks[-1].index[-1].date()),
            "quarters": [f"{q.year} Q{q.quarter}" for q in wanted], "stocks": len(names),
            "always_opposite_raw": int((raw.max(axis=0)[upper] < 0).sum()),
            "together": top(raw, middle_raw, 1), "opposite": top(adjusted, middle_adjusted, -1),
            "held_up": {"together": held_up(raw, 1), "opposite": held_up(adjusted, -1)}, "by_stock": by_stock}
