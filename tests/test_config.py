from engine import config


def test_rules_load_with_a_version():
    loaded = config.load()
    assert len(loaded["version"]) == 12
    assert loaded["rules"]["desks"]["swing"]["risk_per_trade_pct"] == 1
    assert loaded["rules"]["risk"]["max_position_pct"] == 10
    assert loaded["universe"]["pools"] == {"intraday": 100, "swing": 500, "long_term": 500}


def test_layer_weights_add_to_100_for_every_desk():
    weights = config.load()["rules"]["weights_pct"].values()
    for desk in ("intraday", "swing", "long_term"):
        assert sum(layer[desk] for layer in weights) == 100


def test_charges_match_the_research():
    costs = config.load()["costs"]
    assert costs["delivery"]["depository_rs_per_sell"] == 15.34
    assert costs["both"]["exchange_pct"] == 0.00307
