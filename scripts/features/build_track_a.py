#!/usr/bin/env python3
"""
Track A: monthly table of realised variances, drawdowns and features (prereg/track_a.md).

One row per series (ten producers and BASKET) and month t, with:
  rv        target variance of month t: Yang-Zhang from adjusted OHLC (producers) or the
            lag-corrected realised variance of the daily equal-weight basket (BASKET)
  rv_pk, rv_cc   Parkinson and close-to-close variance (robustness only; BASKET: rv_cc)
  dd        largest peak-to-trough fall within month t, from the last close of month t-1
  n_days    valid trading days in month t
  features known at the series' last close of month t (configs/track_a.yaml):
    idx_rv, hrc_rv, ore_rv (log annualised volatility over month t), hrc_absret, hrc_ret,
    log_vix, baa, release (flag for month t+1); idx_rv__<index> for each regional index
    (wrong-market placebo); release_lag1 (flag moved one month later, placebo 3)
  ret_ft    log return from the close of the first trading day of month t to the close of
            the first trading day of month t+1 (economic test; BASKET: simple return,
            equal weight across members)
Months that are not complete in the data are left out.

Also writes the daily log returns used by EWMA and GJR-GARCH (producers from the panel's
adjusted-close returns; BASKET = equal-weight mean, a member without a trading day counts 0).

Reads data/raw/ (prices, inputs, fundamentals/edgar_filings.csv), configs/release_calendar.yaml
and data/processed/panel_daily.csv (run build_panel.py first).
Writes data/processed/track_a/monthly.csv, daily_returns.csv, features_quality.md.

Usage: python3 scripts/features/build_track_a.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from lib import vol  # noqa: E402
from lib.data import latest  # noqa: E402

RAW = REPO / "data" / "raw"
PANEL = REPO / "data" / "processed" / "panel_daily.csv"
OUT = REPO / "data" / "processed" / "track_a"
CFG = REPO / "configs" / "track_a.yaml"
PANEL_CFG = REPO / "configs" / "panel.yaml"
CALENDAR = REPO / "configs" / "release_calendar.yaml"
US_EDGAR = ["NUE", "STLD", "CLF"]
INDICES = ["idx_us_sp500", "idx_eu_stoxx600", "idx_jp_nikkei225", "idx_kr_kospi"]


# --------------------------------------------------------------------------- loading
def load_inputs(cutoff=None):
    """Everything read from disk, cut at `cutoff` (a date: rows dated after it are dropped)."""
    cut = pd.Timestamp(cutoff) if cutoff is not None else None

    px = pd.read_csv(RAW / "prices" / "shares_daily.csv", dtype=str)
    px = latest(px, ["ticker", "date"])
    px["date"] = pd.to_datetime(px["date"])
    for c in ("open", "high", "low", "close", "adj_close", "volume"):
        px[c] = pd.to_numeric(px[c], errors="coerce")

    cols = ["date", "ticker", "ret", "cn_hrc_shfe__ret_known", "iron_ore_dce__ret_known"]
    cols += [f"{i}__ret_known" for i in INDICES]
    pan = pd.read_csv(PANEL, usecols=cols, parse_dates=["date"])

    raw_in = pd.read_csv(RAW / "inputs" / "inputs_daily.csv", dtype=str)
    raw_in = raw_in[raw_in.series.isin(["vix", "us_baa_10y"])]
    raw_in = latest(raw_in, ["date", "series"])
    raw_in["date"] = pd.to_datetime(raw_in["date"])
    raw_in["value"] = pd.to_numeric(raw_in["value"], errors="coerce")

    rel = release_dates()

    if cut is not None:
        px, pan = px[px.date <= cut], pan[pan.date <= cut]
        raw_in = raw_in[raw_in.date <= cut]
        rel = {t: [d for d in ds if d <= cut] for t, ds in rel.items()}
    return px, pan, raw_in, rel


def release_dates():
    """Results release dates per producer: EDGAR 8-K Item 2.02 (US three), else the calendar."""
    f = pd.read_csv(RAW / "fundamentals" / "edgar_filings.csv", dtype=str)
    f = latest(f, ["accn"])
    f = f[(f.form == "8-K") & f["items"].fillna("").str.contains(r"\b2\.02\b")]
    out = {t: sorted(pd.to_datetime(f.loc[f.ticker == t, "date"]).tolist()) for t in US_EDGAR}
    cal = yaml.safe_load(CALENDAR.read_text())
    for t, p in cal["producers"].items():
        out[t] = sorted(pd.Timestamp(r["release_date"]) for r in p["releases"])
    return out


# --------------------------------------------------------------------------- helpers
def log_vol(r, min_days):
    r = np.asarray(r, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < min_days:
        return np.nan
    v = vol.DAYS * np.mean(r**2)
    return 0.5 * np.log(v) if v > 0 else np.nan


def last_known(series: pd.Series, asof, max_age):
    """Last value dated strictly before `asof`; missing if older than max_age days (Stage 3 rule)."""
    s = series[series.index < asof]
    if not len(s) or (asof - s.index[-1]).days > max_age:
        return np.nan
    return s.iloc[-1]


def first_incomplete_month(dates: pd.Series, cutoff=None):
    """The first month not fully in the data. Without a cutoff, the month of the last date is
    taken as incomplete; with a cutoff (point-in-time checks), the cutoff's month is complete."""
    if cutoff is not None:
        return pd.Timestamp(cutoff).to_period("M") + 1
    return dates.max().to_period("M")


# --------------------------------------------------------------------------- build
def build(cutoff=None, cfg=None):
    cfg = cfg or yaml.safe_load(CFG.read_text())
    pcfg = yaml.safe_load(PANEL_CFG.read_text())
    px, pan, raw_in, rel = load_inputs(cutoff)
    mind, fmin = cfg["target"]["min_days"], cfg["feature_min_days"]
    start = pd.Period(cfg["periods"]["history_start"], "M")
    vix = raw_in[raw_in.series == "vix"].set_index("date")["value"].sort_index().dropna()
    vix = np.log(vix[vix > 0])
    baa = raw_in[raw_in.series == "us_baa_10y"].set_index("date")["value"].sort_index().dropna()
    max_age = cfg["regime_max_age_days"]
    rel_months = {t: [d.to_period("M") for d in ds] for t, ds in rel.items()}

    rows, daily = [], []
    for t in cfg["producers"]:
        market = pcfg["producers"][t]["market"]
        p = px[px.ticker == t].sort_values("date")
        p = p[~((p.volume == 0) & (p.high == p.low))]
        p = vol.adjust_ohlc(p)
        p["prev_close"] = p["close"].shift()
        p["m"] = p.date.dt.to_period("M")
        g = pan[pan.ticker == t].sort_values("date").copy()
        g["m"] = g.date.dt.to_period("M")
        daily.append(g[["date", "ticker", "ret"]])
        last_m = first_incomplete_month(g.date, cutoff)
        # first trading day of each month, for holding-period returns
        cum = g.set_index("date")["ret"].fillna(0).cumsum()
        first_day = g.groupby("m").date.min()
        pg = dict(tuple(p.groupby("m")))
        for m, x in g.groupby("m"):
            if m < start or m >= last_m:
                continue
            o = pg.get(m)
            row = {
                "ticker": t,
                "month": str(m),
                "last_date": x.date.max(),
                "n_days": int(x.ret.notna().sum()),
            }
            if o is not None:
                row["rv"] = vol.yang_zhang_var(o.open, o.high, o.low, o.close, o.prev_close, mind)
                row["rv_pk"] = vol.parkinson_var(o.high, o.low, mind)
            row["rv_cc"] = vol.close_var(x.ret, mind)
            row["dd"] = vol.max_drawdown(x.ret.values)
            for i in INDICES:
                row[f"idx_rv__{i}"] = log_vol(x[f"{i}__ret_known"], fmin)
            row["idx_rv"] = row[f"idx_rv__{market}"]
            row["hrc_rv"] = log_vol(x["cn_hrc_shfe__ret_known"], fmin)
            row["ore_rv"] = log_vol(x["iron_ore_dce__ret_known"], fmin)
            hr = x["cn_hrc_shfe__ret_known"]
            row["hrc_ret"] = hr.sum() if hr.notna().sum() >= fmin else np.nan
            row["hrc_absret"] = abs(row["hrc_ret"])
            row["log_vix"] = last_known(vix, row["last_date"], max_age)
            row["baa"] = last_known(baa, row["last_date"], max_age)
            row["release"] = vol.release_flag(rel_months[t], m + 1)
            row["release_lag1"] = vol.release_flag(rel_months[t], m)  # flag moved one month later
            if m + 1 in first_day.index:
                row["ret_ft"] = cum[first_day[m + 1]] - cum[first_day[m]]
            rows.append(row)

    mon = pd.DataFrame(rows)
    daily = pd.concat(daily)
    bas, bdaily = basket(mon, daily, cfg, vix, baa, max_age, mind)
    mon = pd.concat([mon, bas], ignore_index=True)
    mon["last_date"] = pd.to_datetime(mon["last_date"])
    daily = pd.concat([daily, bdaily], ignore_index=True)
    return mon, daily


def basket(mon, daily, cfg, vix, baa, max_age, mind):
    """BASKET rows: equal-weight daily returns, features as set in configs/track_a.yaml."""
    wide = daily.pivot(index="date", columns="ticker", values="ret").sort_index()
    wide = wide[cfg["producers"]]
    br = wide.fillna(0).mean(axis=1)
    bdaily = pd.DataFrame({"date": br.index, "ticker": "BASKET", "ret": br.values})
    m_of = br.index.to_period("M")
    by = mon.set_index(["ticker", "month"])
    china = cfg["basket_china_row"]
    asof_row = cfg["basket_asof_row"]
    rows = []
    for m in sorted(mon.month.unique()):
        x = br[m_of == pd.Period(m, "M")]
        row = {"ticker": "BASKET", "month": m, "n_days": len(x)}
        members = mon[mon.month == m]
        row["last_date"] = members.last_date.max()
        row["rv"] = vol.basket_var(x.values, mind)
        row["rv_cc"] = vol.close_var(x.values, mind)
        row["rv_pk"] = np.nan
        row["dd"] = vol.max_drawdown(x.values)
        # feature 1: log of the mean realised variance of the four regional indices
        vs = []
        for idx, t in cfg["basket_index_rows"].items():
            lv = by.loc[(t, m), f"idx_rv__{idx}"] if (t, m) in by.index else np.nan
            vs.append(np.exp(2 * lv))
        row["idx_rv"] = 0.5 * np.log(np.mean(vs)) if np.all(np.isfinite(vs)) else np.nan
        for i in INDICES:
            row[f"idx_rv__{i}"] = np.nan
        for c in ("hrc_rv", "ore_rv", "hrc_ret", "hrc_absret"):
            row[c] = by.loc[(china, m), c] if (china, m) in by.index else np.nan
        if (asof_row, m) in by.index:
            asof = by.loc[(asof_row, m), "last_date"]
            row["log_vix"] = last_known(vix, asof, max_age)
            row["baa"] = last_known(baa, asof, max_age)
        row["release"] = members.release.mean()
        row["release_lag1"] = members.release_lag1.mean()
        # holding period from each member's first trading day: equal-weight simple return
        r = members.ret_ft.dropna()
        row["ret_ft"] = np.mean(np.expm1(r)) if len(r) == len(cfg["producers"]) else np.nan
        rows.append(row)
    return pd.DataFrame(rows), bdaily


# --------------------------------------------------------------------------- quality
def quality(mon: pd.DataFrame, cfg) -> str:
    cols = ["rv", "rv_pk", "rv_cc", "dd"] + cfg["features"]
    L = ["# Track A monthly table: quality", ""]
    L.append(
        f"{len(mon)} rows, {mon.ticker.nunique()} series, months {mon.month.min()} to {mon.month.max()}."
    )
    L += [
        "",
        "Missing values per series (count):",
        "",
        "| series | rows | " + " | ".join(cols) + " |",
        "|---|---|" + "---|" * len(cols),
    ]
    for t, g in mon.groupby("ticker"):
        L.append(f"| {t} | {len(g)} | " + " | ".join(str(int(g[c].isna().sum())) for c in cols) + " |")
    dev_end = cfg["periods"]["dev_end"]
    L += [
        "",
        f"Median annualised volatility (sqrt of rv) and drawdown event rate, by series, months up to "
        f"{dev_end} only (the test period's target statistics are not shown before --test):",
        "",
        "| series | median vol | P(dd < threshold) |",
        "|---|---|---|",
    ]
    th = cfg["target"]["drawdown_threshold"]
    for t, g in mon[mon.month <= dev_end].groupby("ticker"):
        L.append(f"| {t} | {np.sqrt(g.rv).median():.3f} | {(g.dd < th).mean():.3f} |")
    L += ["", "Release flag: share of months flagged, by series:", ""]
    L += [f"- {t}: {g.release.mean():.2f}" for t, g in mon.groupby("ticker")]
    return "\n".join(L) + "\n"


def main():
    cfg = yaml.safe_load(CFG.read_text())
    mon, daily = build(cfg=cfg)
    OUT.mkdir(parents=True, exist_ok=True)
    mon.to_csv(OUT / "monthly.csv", index=False)
    daily.to_csv(OUT / "daily_returns.csv", index=False)
    (OUT / "features_quality.md").write_text(quality(mon, cfg), encoding="utf-8")
    print(
        f"monthly.csv: {len(mon)} rows, {mon.month.min()} to {mon.month.max()}; "
        f"daily_returns.csv: {len(daily)} rows"
    )


if __name__ == "__main__":
    main()
