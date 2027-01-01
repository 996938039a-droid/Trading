from datetime import date, datetime

import numpy as np
import pytest

from engine import config
from engine.backtest import ml, ml_full
from engine.ingest.store import Store
from tests.test_ml import made_up, sessions

CONFIG = config.load()
RULES = CONFIG["strategies"]["ml_full"]


def table_for(days, upto=None, n=8, every=40, start=400):
    data = {f"S{k}": made_up(days, k) for k in range(n)}
    nifty = made_up(days, 98)
    world = {name: [(d, 100 + (i * (k + 3)) % 17) for i, d in enumerate(days)] for k, name in enumerate(ml_full.SENSITIVE)}
    if upto:
        cut = lambda s: {k: v[:upto] for k, v in s.items()}
        data, nifty = {s: cut(b) for s, b in data.items()}, cut(nifty)
        world = {k: v[:upto] for k, v in world.items()}
    table = ml.pd.DataFrame([{"day": d, "symbol": s} for d in days[start:upto or len(days):every] for s in data])
    return ml_full.extend(table, data, nifty, world, {"S1": "a", "S2": "a"}, CONFIG, say=lambda line: None)


def test_added_factors_do_not_see_the_future():
    days = sessions(1300)
    whole, groups = table_for(days)
    cut, _ = table_for(days, upto=1201)
    names = [c for g in groups.values() for c in g]
    assert len(names) == len(set(names)) == 34
    last = cut["day"].max()
    a, b = (t[t["day"] == last][names].to_numpy(float) for t in (whole, cut))
    assert last == days[1200] and np.allclose(a, b, equal_nan=True)
    assert set(names) <= set(whole.columns) and whole[names].iloc[-1].notna().mean() > 0.9


def test_events_and_expiry():
    assert ml_full.expiry(2024, 2, RULES) == date(2024, 2, 29) and ml_full.expiry(2025, 9, RULES) == date(2025, 9, 30)
    assert ml_full.expiry(2025, 8, RULES) == date(2025, 8, 28)
    day = date(2024, 7, 20)
    found = ml_full.event_factors(day, {day: 14}, RULES)
    assert found["days_to_budget"] == 3 and found["days_since_budget"] == 31 and found["days_to_diwali"] == 31
    assert found["days_to_expiry"] == 5 and found["session_of_month"] == 14
    assert ml_full.event_factors(date(2024, 12, 31), {date(2024, 12, 31): 1}, RULES)["days_to_expiry"] == 30


def test_own_season_uses_earlier_years_only():
    days = np.array(sessions(1300), "datetime64[D]")
    close = np.array([100.0 + i % 260 for i in range(1300)])
    flat = np.full(1300, 50.0)
    assert np.isnan(ml_full.season(days, close, flat, 600, 3))            # only two earlier years
    before = ml_full.season(days, close, flat, 1100, 3)
    close[1101:] = 1
    assert before == ml_full.season(days, close, flat, 1100, 3)


def test_settings_are_chosen_without_the_year_being_tested(monkeypatch):
    rng = np.random.default_rng(1)
    days = [d for d in sessions(1500)[::5] for _ in range(20)]
    table = ml.pd.DataFrame({"day": days, "ends": days, "a": rng.normal(size=len(days)), "b": rng.normal(size=len(days))})
    table["target"] = table["a"] + 0.1 * table["b"]
    rules = RULES | {"least_cases_to_choose": 100, "seeds": 1, "trees": {"max_iter": 5},
                     "settings": [{"max_depth": 1, "min_samples_leaf": 20}, {"max_depth": 3, "min_samples_leaf": 20, "half_life_years": 2}]}
    first, chosen, _ = ml_full.walk(table, ["a", "b"], [2012], rules, say=lambda line: None)
    late = table["day"].map(lambda d: d.year >= 2012)
    table.loc[late, "target"] = rng.normal(size=late.sum())
    again, same, _ = ml_full.walk(table, ["a", "b"], [2012], rules, say=lambda line: None)
    assert chosen == same and np.allclose(first, again, equal_nan=True) and np.isfinite(first).sum() == (table["day"].map(lambda d: d.year) == 2012).sum()


@pytest.mark.parametrize("keep", [False, True])
def test_the_whole_fuller_study_runs_on_made_up_prices(monkeypatch, tmp_path, keep):
    days = sessions(1300)
    halves = [[str(days[800]), str(days[1050])], [str(days[1051]), str(days[-1])]]
    rules = CONFIG["strategies"]
    small = [{"max_depth": 2, "min_samples_leaf": 5}, {"max_depth": 3, "min_samples_leaf": 5, "half_life_years": 2}]
    cfg = CONFIG | {"strategies": rules | {"test": rules["test"] | {"halves": halves},
                                           "common": rules["common"] | {"min_median_value_traded_rs": 0},
                                           "ml": rules["ml"] | {"every_sessions": 20},
                                           "ml_full": RULES | {"hold": 3, "keep": 5, "seeds": 1, "settings": small, "check_years": 1,
                                                               "least_cases_to_choose": 30, "trees": {"max_iter": 5, "max_features": 0.3}}}}
    cfg["universe"] = CONFIG["universe"] | {"min_sessions_to_rank": 20}
    data = {f"S{n}": made_up(days, n) for n in range(8)}
    world = {"sp500": [(d, 100 + i) for i, d in enumerate(days)]}
    monkeypatch.setattr(ml_full.report, "load", lambda *a: (data, made_up(days, 98), made_up(days, 99), world))
    path = tmp_path / "kept.pkl" if keep else None
    run = lambda: "\n".join(ml_full.test(Store(), cfg, datetime(2027, 1, 1), lambda line: None, path))
    text = run()
    assert "Fuller model with the market switch" in text and "first study's factors only" in text and "events" in text
    if keep:
        assert path.exists() and run() == text
