import numpy as np
import pandas as pd

from lib import vol
from lib.stats import dm_loss


def _gbm_ohlc(n, sigma_d, seed=0, steps=200):
    """Daily OHLC from a driftless random walk sampled intraday, with overnight moves."""
    rng = np.random.default_rng(seed)
    o, h, lo, c, pc = [], [], [], [], []
    last = 100.0
    for _ in range(n):
        # half the daily variance overnight, half intraday
        op = last * np.exp(rng.normal(0, sigma_d * np.sqrt(0.5)))
        path = op * np.exp(np.cumsum(rng.normal(0, sigma_d * np.sqrt(0.5 / steps), steps)))
        path = np.concatenate([[op], path])
        pc.append(last)
        o.append(op)
        h.append(path.max())
        lo.append(path.min())
        c.append(path[-1])
        last = path[-1]
    return map(np.array, (o, h, lo, c, pc))


def test_yang_zhang_recovers_variance():
    sigma_d = 0.02
    o, h, lo, c, pc = _gbm_ohlc(4000, sigma_d)
    est = vol.yang_zhang_var(o, h, lo, c, pc)
    true = 252 * sigma_d**2
    # discrete sampling biases the range slightly down; within 10%
    assert abs(est / true - 1) < 0.10


def test_yang_zhang_needs_min_days():
    o, h, lo, c, pc = _gbm_ohlc(10, 0.02)
    assert np.isnan(vol.yang_zhang_var(o, h, lo, c, pc))


def test_adjust_ohlc_removes_split_jump():
    df = pd.DataFrame(
        {
            "open": [100.0, 20.2],
            "high": [101.0, 20.4],
            "low": [99.0, 20.0],
            "close": [100.0, 20.2],
            "adj_close": [20.0, 20.2],  # 5-for-1 split on day 2
        }
    )
    a = vol.adjust_ohlc(df)
    assert np.isclose(a.close[0], 20.0)
    assert abs(np.log(a.open[1] / a.close[0])) < 0.02


def test_basket_var_adds_lag_covariance():
    rng = np.random.default_rng(1)
    x = rng.normal(0, 0.01, 5000)
    # a basket where half of each shock arrives one day late (non-synchronous closes)
    r = 0.5 * x + 0.5 * np.concatenate([[0.0], x[:-1]])
    plain = 252 * np.mean(r**2)
    true = 252 * np.mean(x**2)
    est = vol.basket_var(r)
    assert abs(est / true - 1) < 0.05
    assert plain < 0.6 * true


def test_basket_var_nonpositive_is_missing():
    r = np.array([0.01, -0.01] * 10)
    assert np.isnan(vol.basket_var(r))


def test_max_drawdown():
    r = np.log([1.1, 0.8, 1.05])  # up 10%, down 20%, up 5%
    assert np.isclose(vol.max_drawdown(r), -0.2)
    assert np.isclose(vol.max_drawdown(np.log([0.9, 1.0])), -0.1)  # start counts as a peak
    assert vol.max_drawdown(np.log([1.01, 1.02])) == 0


def test_ewma_var_recursion():
    r = np.array([0.01] * 60 + [0.05])
    out = vol.ewma_var(r, lam=0.94, init_days=60)
    assert np.isclose(out[59], 1e-4)
    assert np.isclose(out[60], 0.94 * 1e-4 + 0.06 * 0.0025)


def test_release_flag_uses_last_year():
    rel = [pd.Period("2016-04", "M"), pd.Period("2016-07", "M")]
    assert vol.release_flag(rel, "2017-04") == 1
    assert vol.release_flag(rel, "2017-05") == 0
    assert vol.release_flag(rel, pd.Period("2017-07", "M")) == 1


def test_parkinson_and_close_var():
    assert np.isclose(vol.close_var([0.01] * 20), 252e-4)
    assert np.isnan(vol.close_var([0.01] * 5))
    assert np.isclose(vol.parkinson_var([np.e] * 20, [1.0] * 20), 252 / (4 * np.log(2)))


def test_dm_loss_sign():
    rng = np.random.default_rng(2)
    d = rng.normal(-0.5, 1, 200)
    t, p, n = dm_loss(d, 2)
    assert t < 0 and p < 0.01 and n == 200
    t2, p2, _ = dm_loss(-d, 2)
    assert p2 > 0.99
