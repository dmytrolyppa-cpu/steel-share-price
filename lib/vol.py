"""Volatility and drawdown helpers for Track A (prereg/track_a.md).

All variances are annualised with 252 trading days and are variances, not volatilities.
numpy and pandas only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DAYS = 252


def adjust_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    """Scale open, high, low and close by adj_close / close (splits and dividends).

    Raw Yahoo OHLC are not adjusted: without this, a split or an ex-dividend day
    shows up as an overnight return.
    """
    out = df.copy()
    k = out["adj_close"].astype(float) / out["close"].astype(float)
    for c in ("open", "high", "low", "close"):
        out[c] = out[c].astype(float) * k
    return out


def yang_zhang_var(open_, high, low, close, prev_close, min_days=15):
    """Yang-Zhang variance of one period from daily adjusted OHLC, annualised.

    prev_close: the previous trading day's close for each day (the first day uses the
    last close before the period). Days with a missing value are dropped. Returns nan
    with fewer than min_days valid days.
    k = 0.34 / (1.34 + (n + 1) / (n - 1)) (Yang and Zhang 2000).
    """
    o, h, lo, c, pc = (np.asarray(x, dtype=float) for x in (open_, high, low, close, prev_close))
    ok = np.isfinite(o) & np.isfinite(h) & np.isfinite(lo) & np.isfinite(c) & np.isfinite(pc)
    ok &= (o > 0) & (h > 0) & (lo > 0) & (c > 0) & (pc > 0)
    n = int(ok.sum())
    if n < min_days:
        return np.nan
    o, h, lo, c, pc = o[ok], h[ok], lo[ok], c[ok], pc[ok]
    ov = np.log(o / pc)
    oc = np.log(c / o)
    hu, ld = np.log(h / o), np.log(lo / o)
    rs = hu * (hu - oc) + ld * (ld - oc)
    k = 0.34 / (1.34 + (n + 1) / (n - 1))
    return DAYS * (ov.var(ddof=1) + k * oc.var(ddof=1) + (1 - k) * rs.mean())


def parkinson_var(high, low, min_days=15):
    """Parkinson (high-low) variance, annualised. Robustness target only."""
    h, lo = np.asarray(high, dtype=float), np.asarray(low, dtype=float)
    ok = np.isfinite(h) & np.isfinite(lo) & (h > 0) & (lo > 0)
    if ok.sum() < min_days:
        return np.nan
    return DAYS * np.mean(np.log(h[ok] / lo[ok]) ** 2) / (4 * np.log(2))


def close_var(returns, min_days=15):
    """Close-to-close realised variance, annualised: 252 x mean of squared log returns."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < min_days:
        return np.nan
    return DAYS * np.mean(r**2)


def basket_var(returns, min_days=15):
    """Realised variance of a basket whose members close at different times.

    252 x (mean of squared daily returns + 2 x mean of products of consecutive returns
    within the period). The lag term restores the covariance that non-synchronous closes
    push into the next day. Returns nan if the result is not positive (prereg: floored at
    zero; a zero variance cannot be scored by QLIKE, so it is reported as missing).
    """
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < min_days:
        return np.nan
    v = DAYS * (np.mean(r**2) + 2 * np.mean(r[1:] * r[:-1]))
    return v if v > 0 else np.nan


def max_drawdown(log_returns) -> float:
    """Largest peak-to-trough fall (a negative fraction) of the path that starts at 1.

    The start (the last close before the period) counts as a peak.
    """
    r = np.nan_to_num(np.asarray(log_returns, dtype=float))
    path = np.exp(np.concatenate([[0.0], np.cumsum(r)]))
    return float((path / np.maximum.accumulate(path) - 1).min())


def ewma_var(returns, lam=0.94, init_days=60) -> np.ndarray:
    """RiskMetrics EWMA variance with zero mean, daily units.

    out[i] is the variance forecast for day i + 1 made after observing day i:
    s2[i] = lam * s2[i-1] + (1 - lam) * r[i]^2, started from the mean of r^2 over the
    first init_days. Missing returns leave the variance unchanged.
    """
    r = np.asarray(returns, dtype=float)
    out = np.full(len(r), np.nan)
    first = r[:init_days]
    first = first[np.isfinite(first)]
    if not len(first):
        return out
    s2 = np.mean(first**2)
    for i, x in enumerate(r):
        if np.isfinite(x):
            s2 = lam * s2 + (1 - lam) * x * x
        out[i] = s2
    return out


def release_flag(release_months, target_month) -> int:
    """1 if a results release fell in the calendar month one year before target_month.

    release_months: iterable of pandas Periods (monthly). The rule uses only releases at
    least eleven months before the forecast origin, so it is known in advance.
    """
    prior = pd.Period(target_month, freq="M") - 12
    return int(prior in set(release_months))
