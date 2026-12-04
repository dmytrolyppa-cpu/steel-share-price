"""Statistics used across the research tracks.

Each function matches the version already used in the finished stages, so results are
comparable:
- bh: Benjamini-Hochberg, as in stage2b_steel_economics.py, stage3_models.py, margins_earnings.py
- nw_lags, nw_t: Newey-West rule of thumb and t-statistic, as in stage2*.py and stage3_models.py
- dm_test: Diebold-Mariano with the Harvey-Leybourne-Newbold correction, as in margins_earnings.py
- clark_west: Clark-West on a series of loss differentials, as in stage3_models.py

New here: oos_r2, qlike, mse_log, dm_loss for the volatility work of Track A.
numpy and scipy only.
"""

from __future__ import annotations

import numpy as np
from scipy import stats


def bh(p):
    """Benjamini-Hochberg adjusted p-values. Missing values stay missing."""
    p = np.asarray(p, dtype=float)
    out = np.full(len(p), np.nan)
    ok = np.isfinite(p)
    q = p[ok]
    if not len(q):
        return out
    order = np.argsort(q)
    ranked = q[order] * len(q) / (np.arange(len(q)) + 1)
    adj = np.minimum.accumulate(ranked[::-1])[::-1]
    res = np.empty(len(q))
    res[order] = np.minimum(adj, 1)
    out[ok] = res
    return out


def nw_lags(n):
    """Newey-West lag rule of thumb: floor(4 (n/100)^(2/9))."""
    return int(np.floor(4 * (n / 100) ** (2 / 9)))


def nw_t(x, lags):
    """t-statistic of the mean of x with a Newey-West (Bartlett) variance.

    Returns (t, n). Missing values are dropped; fewer than 10 values gives (nan, n).
    """
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 10:
        return np.nan, n
    e = x - x.mean()
    v = np.sum(e * e) / n
    for k in range(1, lags + 1):
        v += 2 * (1 - k / (lags + 1)) * np.sum(e[k:] * e[:-k]) / n
    return x.mean() / np.sqrt(v / n), n


def dm_test(e_model, e_bench):
    """Diebold-Mariano on squared errors, h = 1, Harvey-Leybourne-Newbold correction.

    Returns (statistic, one-sided p-value for "model more accurate than benchmark").
    """
    e_model = np.asarray(e_model, dtype=float)
    e_bench = np.asarray(e_bench, dtype=float)
    d = e_model**2 - e_bench**2
    n = len(d)
    if n < 5 or np.var(d) == 0:
        return np.nan, np.nan
    dm = d.mean() / np.sqrt(np.var(d) / n)
    dm *= np.sqrt((n - 1) / n)
    return dm, stats.t.cdf(dm, n - 1)


def dm_loss(d, lags):
    """Diebold-Mariano on a series of loss differentials d = loss_model - loss_bench.

    Newey-West variance with the given lags; Student t with n - 1 degrees of freedom.
    Returns (statistic, one-sided p-value for "model has the lower loss", n).
    Used for QLIKE, where dm_test (squared errors only) does not apply.
    """
    t, n = nw_t(d, lags)
    if not np.isfinite(t):
        return np.nan, np.nan, n
    return t, stats.t.cdf(t, n - 1), n


def clark_west(y, f_model, f_bench, lags=0):
    """Clark-West test that a larger model beats a nested benchmark.

    y, f_model, f_bench: arrays over time (for a panel, average the adjusted loss
    differential by period first and pass lags as in stage3_models.py).
    Returns (t, one-sided p-value).
    """
    y = np.asarray(y, dtype=float)
    fm = np.asarray(f_model, dtype=float)
    fb = np.asarray(f_bench, dtype=float)
    f = (y - fb) ** 2 - ((y - fm) ** 2 - (fb - fm) ** 2)
    t, _ = nw_t(f, lags)
    p = 1 - stats.norm.cdf(t) if np.isfinite(t) else np.nan
    return t, p


def oos_r2(y, f_model, f_bench):
    """Out-of-sample R-squared of a forecast against a benchmark forecast."""
    y = np.asarray(y, dtype=float)
    e_m = y - np.asarray(f_model, dtype=float)
    e_b = y - np.asarray(f_bench, dtype=float)
    return 1 - np.sum(e_m**2) / np.sum(e_b**2)


def qlike(var_true, var_fcst):
    """QLIKE loss for variance forecasts (Patton 2011), per observation.

    var_true / var_fcst - log(var_true / var_fcst) - 1. Zero when the forecast is
    exact, always non-negative, and robust to noise in the realised-variance proxy.
    Inputs are variances, not volatilities.
    """
    r = np.asarray(var_true, dtype=float) / np.asarray(var_fcst, dtype=float)
    return r - np.log(r) - 1


def mse_log(vol_true, vol_fcst):
    """Squared error of log volatility, per observation."""
    return (np.log(np.asarray(vol_true, dtype=float)) - np.log(np.asarray(vol_fcst, dtype=float))) ** 2
