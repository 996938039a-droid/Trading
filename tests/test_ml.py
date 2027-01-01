import random
from datetime import date, datetime, timedelta

from engine import config
from engine.backtest import ml
from engine.ingest.store import Store

CONFIG = config.load()


def made_up(days, seed):
    rng, price, out = random.Random(seed), 100.0, {k: [] for k in ("date", "open", "high", "low", "close", "volume")}
    for day in days:
        open_, price = price, price * (1 + rng.gauss(0.001, 0.02))
        for k, v in zip(out, (day, open_, max(open_, price) * 1.01, min(open_, price) * 0.99, price, rng.choice((1e6, 3e6)))):
            out[k].append(v)
    return out


def sessions(n):
    days, d = [], date(2008, 1, 1)
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def test_factors_do_not_see_the_future():
    days = sessions(400)
    stock, nifty = made_up(days, 1), made_up(days, 2)
    series = ml.pd.Series(nifty["close"], index=days)
    whole = ml.price_table(stock, series).iloc[300]
    cut = ml.price_table({k: v[:301] for k, v in stock.items()}, series.iloc[:301]).iloc[300]
    assert ml.np.allclose(whole.to_numpy(), cut.to_numpy(), equal_nan=True)


def test_training_uses_only_finished_returns():
    table = ml.pd.DataFrame({"day": [date(2010, 6, 1), date(2010, 12, 20), date(2011, 2, 1)],
                             "ends": [date(2010, 7, 1), date(2011, 1, 20), date(2011, 3, 1)], "a": [1.0, 2.0, 3.0], "target": [0.1, 0.2, 0.3]})
    seen = []

    class Model:
        def fit(self, x, y):
            seen.append(len(x))
            return self

        def predict(self, x):
            return ml.np.zeros(len(x))

    ml.walk_forward(table, ["a"], Model, [2011], False, say=lambda line: None)
    assert seen == [1]          # the December case had not finished when 2011 began


def test_the_whole_study_runs_on_made_up_prices(monkeypatch):
    days = sessions(1300)
    halves = [[str(days[800]), str(days[1050])], [str(days[1051]), str(days[-1])]]
    rules = CONFIG["strategies"]
    cfg = CONFIG | {"strategies": rules | {"test": rules["test"] | {"halves": halves},
                                           "common": rules["common"] | {"min_median_value_traded_rs": 0},
                                           "ml": rules["ml"] | {"every_sessions": 20, "hold": 3, "keep": 5,
                                                                "trees": rules["ml"]["trees"] | {"max_iter": 10, "min_samples_leaf": 5}}}}
    cfg["universe"] = CONFIG["universe"] | {"min_sessions_to_rank": 20}
    data = {f"S{n}": made_up(days, n) for n in range(8)}
    world = {"sp500": [(d, 100 + i) for i, d in enumerate(days)]}
    monkeypatch.setattr(ml.report, "load", lambda *a: (data, made_up(days, 98), made_up(days, 99), world))
    text = "\n".join(ml.test(Store(), cfg, datetime(2027, 1, 1), say=lambda line: None))
    assert "Boosted trees: rank skill" in text and "Ridge regression with the market switch" in text and "what mattered" in text


def test_alike_factors_are_dropped_and_indicators_see_no_future():
    rng = ml.np.random.default_rng(1)
    a, b = rng.normal(size=500), rng.normal(size=500)
    assert ml.kept_columns(ml.np.column_stack([a, a * 2, b]), 0.9) == [0, 2]
    days = sessions(400)
    table = ml.price_table(made_up(days, 1), ml.pd.Series(made_up(days, 2)["close"], index=days))
    assert len(table.columns) == 51 and table.iloc[300].notna().all()
