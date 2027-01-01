"""The candidate study on made-up prices."""

from engine.backtest import candidates


def test_scores_use_only_the_past_and_rank_the_right_way():
    up = [100 * 1.002 ** n * (1.01 if n % 2 else 1) for n in range(300)]
    wild = [100 * (1.05 if n % 2 else 1) for n in range(300)]
    assert candidates.score("momentum", up, 299) > candidates.score("momentum", wild, 299)
    assert candidates.score("low_vol", up, 299) > candidates.score("low_vol", wild, 299)
    assert candidates.score("near_high", up, 299) == up[299] / max(up[47:300])
    assert candidates.score("momentum", up[:200], 199) is None
    assert candidates.score("momentum", up + [1.0] * 50, 299) == candidates.score("momentum", up, 299)
