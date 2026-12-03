#!/usr/bin/env python3
"""
Stage 2b: steel economics. Retests Stage 2 with real steel prices (Chinese HRC and rebar
futures) and margin proxies, and asks the question at a monthly horizon, where slow
signals have a chance: does the level of a steel margin, or US steel activity, predict
producers' share returns over the next 1, 3 and 6 months?

Reads the Stage 0 panels (run scripts/features/build_panel.py first) and writes
data/processed/stage2b/ (git-ignored, rebuilt each run):

  coverage.csv          first and last date and number of values of each new series
  weekly_factor.csv     per producer: weekly return on market, FX and the Stage 2 core inputs,
                        plus Chinese HRC (core_cn_hrc) or the Chinese chain (core_cn_chain:
                        HRC, Dalian iron ore, Dalian coke). Newey-West errors. R-squared gain
                        over core and a joint Wald p-value for the added inputs.
  weekly_granger.csv    do last week's (or the last 4 weeks') Chinese futures moves or spread
                        changes help predict this week's share return, beyond the share's and
                        the market's own past? And the reverse. Benjamini-Hochberg adjusted.
  monthly_panel.csv     one row per producer and month: returns, targets, predictors
  monthly_predictive.csv  pooled predictive regressions, one predictor at a time:
                        next-h-month return (raw, or in excess of a beta-adjusted market) on
                        a predictor known at the end of month t, producer fixed effects,
                        Driscoll-Kraay errors (robust to the common shock across producers
                        and to overlapping horizons). All regions together and by region.
  monthly_oos.csv       the same regressions estimated on an expanding window (refit every
                        month, gap = horizon), forecasts from 2020-01: out-of-sample R-squared
                        against each producer's historical mean and against zero, Clark-West test
  errors.txt            any analysis that failed (the others still run)
  summary.md            main results in readable form
  spreads.png           margin proxies over time (with matplotlib)

Predictors are standardised (z-scores), so a coefficient is the change in the h-month log
return for a one-standard-deviation move in the predictor. Spread levels are persistent,
so in-sample t-statistics overstate significance (Stambaugh bias); the out-of-sample test
is the check that matters.

Only numpy, pandas, scipy and pyyaml are needed (matplotlib optional, for the chart).

Usage (from the repo root):
  python3 scripts/analysis/stage2b_steel_economics.py
"""
import sys
import traceback
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats

REPO = Path(__file__).resolve().parents[2]
PROCESSED = REPO / "data" / "processed"
OUT = PROCESSED / "stage2b"
CONFIG = REPO / "configs" / "panel.yaml"

REGION_ORDER = ["US", "EU", "JP", "KR"]
CORE = {"ore": "iron_ore_futures", "hrc": "us_hrc_futures", "brent": "brent_spot", "dce": "coking_coal_dce"}
CN = {"cn_hrc": "cn_hrc_shfe", "cn_rebar": "cn_rebar_shfe", "ore_dce": "iron_ore_dce", "coke_dce": "coke_dce"}
SPREADS = {"cn_margin_hrc": "China HRC margin", "cn_margin_rebar": "China rebar margin",
           "us_hrc_ore_spread": "US HRC over iron ore"}
LABEL = {"mkt": "Market", "fx": "Local FX per USD", "ore": "Iron ore (CME)", "hrc": "HRC (CME)",
         "brent": "Brent oil", "dce": "Coking coal (DCE)", "cn_hrc": "China HRC (SHFE)",
         "cn_rebar": "China rebar (SHFE)", "ore_dce": "Iron ore (DCE)", "coke_dce": "Coke (DCE)",
         "d_cn_margin_hrc": "China HRC margin, change", "d_us_hrc_ore_spread": "US HRC-ore spread, change"}
WEEKLY_SPECS = {"core_cn_hrc": ["cn_hrc"], "core_cn_chain": ["cn_hrc", "ore_dce", "coke_dce"]}
GRANGER_LAGS = (1, 4)
HORIZONS = (1, 3, 6)
TARGETS = {"raw": "Raw return", "excess": "Excess over beta x market"}
BETA_WINDOW, BETA_MIN = 36, 24          # months, for the excess-return target
OOS_START = "2020-01"
OOS_MIN_TRAIN = 48                      # months of usable history before the first forecast

errors = []


def step(name, fn, *args):
    """Run one analysis; record a failure and carry on."""
    try:
        out = fn(*args)
        print(f"ok    {name}")
        return out
    except Exception as e:  # noqa: BLE001 - report every failure, keep going
        errors.append(f"{name}: {type(e).__name__}: {e}\n{traceback.format_exc()}")
        print(f"FAIL  {name}: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def nw_lags(n):
    """Newey-West lag rule of thumb: floor(4 (n/100)^(2/9))."""
    return int(np.floor(4 * (n / 100) ** (2 / 9)))


def bh(p):
    """Benjamini-Hochberg adjusted p-values (NaN kept)."""
    p = np.asarray(p, dtype=float)
    out = np.full_like(p, np.nan)
    ok = ~np.isnan(p)
    q = p[ok]
    if q.size == 0:
        return out
    order = np.argsort(q)
    ranked = q[order] * q.size / np.arange(1, q.size + 1)
    adj = np.minimum.accumulate(ranked[::-1])[::-1]
    res = np.empty_like(q)
    res[order] = np.minimum(adj, 1.0)
    out[ok] = res
    return out


def bartlett_long_run(s, L):
    """Long-run variance (sum, not mean) of a score series s (T x k) with Bartlett weights."""
    s = np.atleast_2d(s.T).T if s.ndim == 1 else s
    S = s.T @ s
    for lag in range(1, L + 1):
        w = 1 - lag / (L + 1)
        G = s[lag:].T @ s[:-lag]
        S += w * (G + G.T)
    return S


def ols_hac(y, X, L):
    """OLS with Newey-West (Bartlett) covariance. X includes the constant."""
    XtX_inv = np.linalg.inv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b
    S = bartlett_long_run(X * e[:, None], L)
    V = XtX_inv @ S @ XtX_inv
    se = np.sqrt(np.diag(V))
    r2 = 1 - (e @ e) / ((y - y.mean()) @ (y - y.mean()))
    return b, se, V, r2


def wald_p(b, V, idx):
    bb, VV = b[idx], V[np.ix_(idx, idx)]
    stat = float(bb @ np.linalg.solve(VV, bb))
    return stat, float(stats.chi2.sf(stat, len(idx)))


def stars(p):
    if p is None or np.isnan(p):
        return ""
    return "***" if p < 0.01 else "**" if p < 0.05 else "*" if p < 0.10 else ""


# --------------------------------------------------------------------------- data

def load():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    region = {t: p["region"] for t, p in cfg["producers"].items()}
    daily = pd.read_csv(PROCESSED / "panel_daily.csv", parse_dates=["date"])
    weekly = pd.read_csv(PROCESSED / "panel_weekly.csv", parse_dates=["date", "week_end"])
    return cfg, region, daily, weekly


def coverage(daily):
    rows = []
    g = daily[daily["ticker"] == daily["ticker"].iloc[0]]
    cols = ([f"{s}__ret_known" for s in CN.values()] + [f"{s}__lvl_known" for s in SPREADS] +
            ["us_steel_capu__lvl", "us_steel_ip__lvl"])
    for c in cols:
        if c not in daily:
            rows.append({"column": c, "status": "missing (not fetched or not in panel)"})
            continue
        s = daily.set_index("date")[c].dropna()
        rows.append({"column": c, "status": "ok", "first": s.index.min().date() if len(s) else None,
                     "last": s.index.max().date() if len(s) else None,
                     "rows_with_value": int(s.size), "share_of_rows": float(daily[c].notna().mean())})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- weekly

def design(g, keys, known=False):
    suffix = "__ret_known" if known else "__ret"
    X = pd.DataFrame({"mkt": g["mkt" + suffix]}, index=g.index)
    if g["fx_local" + suffix].notna().any():
        X["fx"] = g["fx_local" + suffix]
    for k in keys:
        X[k] = g[{**CORE, **CN}[k] + suffix]
    return X


def weekly_factor(weekly):
    missing = [s for s in CN.values() if f"{s}__ret" not in weekly]
    if missing:
        raise RuntimeError(f"Chinese futures not in the panel: {', '.join(missing)}")
    rows = []
    for t, g in weekly.groupby("ticker", sort=False):
        g = g.sort_values("date")
        all_keys = list(CORE) + sorted({k for v in WEEKLY_SPECS.values() for k in v})
        X_all = design(g, all_keys)
        d = pd.concat([g["ret"].rename("y"), X_all], axis=1).dropna()   # same rows for every spec
        if len(d) < 100:
            continue
        y = d["y"].to_numpy()
        L = nw_lags(len(d))
        base_cols = [c for c in ["mkt", "fx"] if c in d] + list(CORE)
        Xc = np.column_stack([np.ones(len(d)), d[base_cols].to_numpy()])
        _, _, _, r2_core = ols_hac(y, Xc, L)
        for spec, add in WEEKLY_SPECS.items():
            cols = base_cols + add
            Xc = np.column_stack([np.ones(len(d)), d[cols].to_numpy()])
            b, se, V, r2 = ols_hac(y, Xc, L)
            idx = [1 + cols.index(k) for k in add]
            _, jp = wald_p(b, V, idx)
            for k in add:
                i = 1 + cols.index(k)
                tt = b[i] / se[i]
                rows.append({"ticker": t, "spec": spec, "var": k, "label": LABEL[k], "beta": b[i], "se": se[i],
                             "t": tt, "p": 2 * stats.norm.sf(abs(tt)), "n": len(d), "r2_core": r2_core,
                             "r2": r2, "r2_gain": r2 - r2_core, "added_joint_p": jp,
                             "start": g.loc[d.index, "date"].min().date()})
    return pd.DataFrame(rows)


def weekly_granger(weekly):
    rows = []
    inputs = {k: f"{v}__ret_known" for k, v in CN.items()}
    for sp in ("cn_margin_hrc", "us_hrc_ore_spread"):
        if f"{sp}__lvl_known" in weekly:
            inputs[f"d_{sp}"] = None
    for t, g in weekly.groupby("ticker", sort=False):
        g = g.sort_values("date").reset_index(drop=True)
        y, m = g["ret"], g["mkt__ret_known"]
        for k, col in inputs.items():
            if col is None:
                x = g[f"{k[2:]}__lvl_known"].diff()
            elif col in g:
                x = g[col]
            else:
                continue
            for p in GRANGER_LAGS:
                for direction, dep, other in (("input -> share", y, x), ("share -> input", x, y)):
                    cols = {"dep": dep}
                    for j in range(1, p + 1):
                        cols[f"dep_l{j}"] = dep.shift(j)
                        cols[f"mkt_l{j}"] = m.shift(j)
                        cols[f"oth_l{j}"] = other.shift(j)
                    d = pd.DataFrame(cols).dropna()
                    if len(d) < 100:
                        continue
                    names = list(d.columns[1:])
                    Xc = np.column_stack([np.ones(len(d)), d[names].to_numpy()])
                    b, se, V, _ = ols_hac(d["dep"].to_numpy(), Xc, nw_lags(len(d)))
                    idx = [1 + names.index(f"oth_l{j}") for j in range(1, p + 1)]
                    stat, pv = wald_p(b, V, idx)
                    rows.append({"ticker": t, "input": LABEL[k], "direction": direction, "lags": p, "n": len(d),
                                 "stat": stat, "p": pv, "sum_of_lag_coefs": float(b[idx].sum())})
    df = pd.DataFrame(rows)
    df["p_bh"] = np.nan
    for _, idx in df.groupby(["direction", "lags"]).groups.items():
        df.loc[idx, "p_bh"] = bh(df.loc[idx, "p"])
    return df


# --------------------------------------------------------------------------- monthly panel

PREDICTORS = {}     # name -> (label, group); filled by monthly_panel


def _add(name, label, group, values, frame):
    frame[name] = values
    PREDICTORS[name] = (label, group)


def monthly_panel(daily, region):
    d = daily.sort_values(["ticker", "date"]).copy()
    d["month"] = d["date"].dt.to_period("M")
    last_day = d["date"].max()
    last_month = last_day.to_period("M")
    month_complete = last_day >= (last_month.to_timestamp() + pd.offsets.BMonthEnd(0))
    out = []
    for t, g in d.groupby("ticker", sort=False):
        gm = g.groupby("month")
        m = pd.DataFrame({"ret": gm["ret"].sum(min_count=1), "mkt": gm["mkt__ret"].sum(min_count=1),
                          "n_days": gm["date"].size(), "date": gm["date"].last()})
        if not month_complete:
            m = m[m.index < last_month]
        m["ticker"], m["region"] = t, region[t]
        # targets: sums over months t+1..t+h; beta from the trailing window ending at t
        cov = m["ret"].rolling(BETA_WINDOW, min_periods=BETA_MIN).cov(m["mkt"])
        var = m["mkt"].rolling(BETA_WINDOW, min_periods=BETA_MIN).var()
        m["beta_mkt"] = cov / var
        for h in HORIZONS:
            raw = sum(m["ret"].shift(-k) for k in range(1, h + 1))     # missing month -> missing target
            mk = sum(m["mkt"].shift(-k) for k in range(1, h + 1))
            m[f"y_raw_h{h}"] = raw
            m[f"y_excess_h{h}"] = raw - m["beta_mkt"] * mk

        # predictors: values known at the producer's last close of month t
        last = gm.last()                     # last non-missing value within the month
        for sp, lab in SPREADS.items():
            c = f"{sp}__lvl_known"
            if c not in g:
                continue
            lvl = last[c].reindex(m.index)
            _add(f"{sp}_level", f"{lab}, level", "margin", lvl, m)
            _add(f"{sp}_dev12", f"{lab}, vs 12-month average", "margin",
                 lvl - lvl.rolling(12, min_periods=12).mean(), m)
            _add(f"{sp}_chg3", f"{lab}, 3-month change", "margin", lvl - lvl.shift(3), m)
        if {"us_steel_mill_ppi__lvl", "us_scrap_ppi__lvl"} <= set(g.columns):
            eaf = (last["us_steel_mill_ppi__lvl"] - last["us_scrap_ppi__lvl"]).reindex(m.index)
            _add("us_eaf_level", "US steel PPI over scrap PPI (log), level", "margin", eaf, m)
            _add("us_eaf_dev12", "US steel PPI over scrap PPI, vs 12-month average", "margin",
                 eaf - eaf.rolling(12, min_periods=12).mean(), m)
            _add("us_eaf_chg3", "US steel PPI over scrap PPI, 3-month change", "margin", eaf - eaf.shift(3), m)
        for k, s in CN.items():
            c = f"{s}__ret_known"
            if c not in g:
                continue
            r1 = gm[c].sum(min_count=1).reindex(m.index)
            if k == "cn_hrc":
                _add("cn_hrc_ret1", "China HRC, 1-month return", "china", r1, m)
            _add(f"{k}_ret3", f"{LABEL[k]}, 3-month return", "china", r1.rolling(3, min_periods=3).sum(), m)
        if "us_steel_capu__lvl" in g:
            capu = np.exp(last["us_steel_capu__lvl"]).reindex(m.index)
            _add("us_capu_level", "US steel capacity utilisation, level", "activity", capu, m)
            _add("us_capu_chg3", "US steel capacity utilisation, 3-month change", "activity", capu - capu.shift(3), m)
        if "us_steel_ip__lvl" in g:
            ip = last["us_steel_ip__lvl"].reindex(m.index)
            _add("us_ip_yoy", "US steel production, 12-month change", "activity", ip - ip.shift(12), m)
        if "us_steel_mill_ppi__lvl" in g:
            ppi = last["us_steel_mill_ppi__lvl"].reindex(m.index)
            _add("us_steel_ppi_chg3", "US steel PPI, 3-month change", "activity", ppi - ppi.shift(3), m)
        out.append(m.reset_index())
    panel = pd.concat(out, ignore_index=True)
    panel["month"] = panel["month"].astype(str)
    return panel


# --------------------------------------------------------------------------- monthly regressions

def within(df, cols):
    return df[cols] - df.groupby("ticker")[cols].transform("mean")


def fe_fit(df, ycol, xcol, h):
    """Pooled OLS with producer fixed effects, Driscoll-Kraay errors. x is z-scored on the sample."""
    d = df[["ticker", "month", ycol, xcol]].dropna()
    if d["month"].nunique() < 36:
        return None
    sd = d[xcol].std()
    if not sd > 0:
        return None
    d = d.assign(x=(d[xcol] - d[xcol].mean()) / sd)
    w = within(d, [ycol, "x"])
    x, y = w["x"].to_numpy(), w[ycol].to_numpy()
    sxx = x @ x
    b = (x @ y) / sxx
    e = y - b * x
    score = pd.Series(x * e).groupby(d["month"].to_numpy()).sum().sort_index().to_numpy()
    T = len(score)
    L = max(nw_lags(T), h)
    V = bartlett_long_run(score[:, None], L)[0, 0] / sxx ** 2
    se = np.sqrt(V * T / (T - 1))
    tt = b / se
    return {"coef": b, "se": se, "t": tt, "p": 2 * stats.t.sf(abs(tt), T - 1), "n": len(d), "months": T,
            "r2_within": 1 - (e @ e) / (y @ y), "first": d["month"].min(), "last": d["month"].max(),
            "dk_lags": L}


def monthly_predictive(panel):
    rows = []
    for xcol, (label, group) in PREDICTORS.items():
        for tgt in TARGETS:
            for h in HORIZONS:
                ycol = f"y_{tgt}_h{h}"
                for reg in ["All"] + REGION_ORDER:
                    sub = panel if reg == "All" else panel[panel["region"] == reg]
                    r = fe_fit(sub, ycol, xcol, h)
                    if r is None:
                        continue
                    rows.append({"predictor": xcol, "label": label, "group": group, "target": tgt,
                                 "horizon_m": h, "region": reg, **r})
    df = pd.DataFrame(rows)
    df["coef_pct"] = df["coef"] * 100
    df["p_bh"] = np.nan
    for _, idx in df.groupby(["target", "horizon_m", "region"]).groups.items():
        df.loc[idx, "p_bh"] = bh(df.loc[idx, "p"])
    return df


def oos_one(panel, ycol, xcol, h):
    d = panel[["ticker", "month", ycol, xcol]].dropna().copy()
    d["mi"] = pd.PeriodIndex(d["month"], freq="M").astype("int64")
    start = pd.Period(OOS_START, freq="M").ordinal
    months = sorted(d.loc[d["mi"] >= start, "mi"].unique())
    first_mi = d["mi"].min()
    recs = []
    for t in months:
        tr = d[d["mi"] <= t - h]              # targets fully realised by the end of month t
        if tr["mi"].nunique() < OOS_MIN_TRAIN or t - first_mi < OOS_MIN_TRAIN:
            continue
        te = d[d["mi"] == t]
        my = tr.groupby("ticker")[ycol].mean()
        mx = tr.groupby("ticker")[xcol].mean()
        xd = tr[xcol] - tr["ticker"].map(mx)
        yd = tr[ycol] - tr["ticker"].map(my)
        sxx = float(xd @ xd)
        b = float(xd @ yd) / sxx if sxx > 0 else 0.0
        te = te[te["ticker"].isin(my.index)]
        bench = te["ticker"].map(my)
        pred = bench + b * (te[xcol] - te["ticker"].map(mx))
        recs.append(pd.DataFrame({"mi": t, "ticker": te["ticker"], "y": te[ycol], "pred": pred, "bench": bench}))
    if not recs:
        return None
    r = pd.concat(recs, ignore_index=True)
    e_m, e_b = r["y"] - r["pred"], r["y"] - r["bench"]
    r2_mean = 1 - (e_m ** 2).sum() / (e_b ** 2).sum()
    r2_zero = 1 - (e_m ** 2).sum() / (r["y"] ** 2).sum()
    # Clark-West: adjusted loss differential, averaged across producers each month
    f = e_b ** 2 - (e_m ** 2 - (r["bench"] - r["pred"]) ** 2)
    fm = f.groupby(r["mi"]).mean().sort_index().to_numpy()
    T = len(fm)
    L = max(nw_lags(T), h - 1)
    lrv = bartlett_long_run((fm - fm.mean())[:, None], L)[0, 0] / T
    cw_t = fm.mean() / np.sqrt(lrv / T) if lrv > 0 else np.nan
    return {"oos_r2_vs_mean": r2_mean, "oos_r2_vs_zero": r2_zero, "cw_t": cw_t,
            "cw_p_one_sided": float(stats.norm.sf(cw_t)) if np.isfinite(cw_t) else np.nan,
            "hit_rate": float((np.sign(r["pred"] - r["bench"]) == np.sign(r["y"] - r["bench"])).mean()),
            "forecasts": len(r), "months": T,
            "first": str(pd.Period(ordinal=int(r["mi"].min()), freq="M")),
            "last": str(pd.Period(ordinal=int(r["mi"].max()), freq="M"))}


def monthly_oos(panel):
    rows = []
    for xcol, (label, group) in PREDICTORS.items():
        for tgt in TARGETS:
            for h in HORIZONS:
                r = oos_one(panel, f"y_{tgt}_h{h}", xcol, h)
                if r is not None:
                    rows.append({"predictor": xcol, "label": label, "group": group, "target": tgt,
                                 "horizon_m": h, **r})
    df = pd.DataFrame(rows)
    if not df.empty:
        df["cw_p_bh"] = np.nan
        for _, idx in df.groupby(["target", "horizon_m"]).groups.items():
            df.loc[idx, "cw_p_bh"] = bh(df.loc[idx, "cw_p_one_sided"])
    return df


# --------------------------------------------------------------------------- outputs

def write_summary(res):
    L = ["# Stage 2b: steel economics (Chinese steel futures, margins, US steel activity)", "",
         "Generated by `scripts/analysis/stage2b_steel_economics.py` from the Stage 0 panels. "
         "Stars: * 10%, ** 5%, *** 1%.", ""]
    cov = res.get("coverage")
    if cov is not None:
        L += ["## New series in the panel", "", "| column | status | first | last | share of rows |", "|---|---|---|---|---|"]
        for _, r in cov.iterrows():
            share = f"{r['share_of_rows']:.0%}" if r.get("status") == "ok" else ""
            L.append(f"| {r['column']} | {r['status']} | {r.get('first', '') or ''} | {r.get('last', '') or ''} | {share} |")
        L.append("")

    wf = res.get("weekly_factor")
    if wf is not None and not wf.empty:
        L += ["## Weekly: Chinese steel prices added to the Stage 2 core model", "",
              "Betas on the weekly overlap return (Newey-West). R² gain is over the core model "
              "(market, FX, iron ore, HRC, Brent, Dalian coking coal) on the same weeks.", "",
              "| ticker | China HRC beta (core + HRC) | R² core | R² gain, + China HRC | R² gain, + HRC, ore, coke (DCE) | joint p, chain |",
              "|---|---|---|---|---|---|"]
        for t, g in wf.groupby("ticker", sort=False):
            a = g[(g["spec"] == "core_cn_hrc") & (g["var"] == "cn_hrc")]
            c = g[g["spec"] == "core_cn_chain"]
            if a.empty or c.empty:
                continue
            a = a.iloc[0]
            L.append(f"| {t} | {a['beta']:+.2f}{stars(a['p'])} | {a['r2_core']:.2f} | {a['r2_gain']:+.3f} | "
                     f"{c['r2_gain'].iloc[0]:+.3f} | {c['added_joint_p'].iloc[0]:.3f} |")
        L.append("")

    gr = res.get("weekly_granger")
    if gr is not None and not gr.empty:
        L += ["## Weekly Granger tests (strict 'known' alignment; Benjamini-Hochberg adjusted)", "",
              "Number of producers (of 10) where past moves help predict, adjusted p < 0.05:", "",
              "| input | input → share, 1 lag | input → share, 4 lags | share → input, 1 lag | share → input, 4 lags |",
              "|---|---|---|---|---|"]
        for inp, g in gr.groupby("input", sort=False):
            cells = []
            for direction in ("input -> share", "share -> input"):
                for p in GRANGER_LAGS:
                    s = g[(g["direction"] == direction) & (g["lags"] == p)]
                    cells.append(f"{int((s['p_bh'] < 0.05).sum())} of {s['ticker'].nunique()}")
            L.append(f"| {inp} | " + " | ".join(cells) + " |")
        L.append("")

    mp = res.get("monthly_predictive")
    if mp is not None and not mp.empty:
        allr = mp[mp["region"] == "All"]
        cols = [(t, h) for t in TARGETS for h in HORIZONS]
        L += ["## Monthly: does a predictor known at month-end forecast the next h months? (in-sample)", "",
              "Pooled across the 10 producers, producer fixed effects, Driscoll-Kraay errors. Coefficient = "
              "change in the h-month log return, in %, for a one-standard-deviation higher predictor. "
              "'Excess' subtracts a 36-month beta times the regional market. Persistent predictors (levels) "
              "have inflated t-statistics; see the out-of-sample table.", "",
              "| predictor | months | " + " | ".join(f"{t} {h}m" for t, h in cols) + " |",
              "|---|---|" + "---|" * len(cols)]
        for xcol, g in allr.groupby("predictor", sort=False):
            cells = []
            for t, h in cols:
                s = g[(g["target"] == t) & (g["horizon_m"] == h)]
                cells.append(f"{s['coef_pct'].iloc[0]:+.2f}{stars(s['p'].iloc[0])}" if len(s) else "")
            L.append(f"| {g['label'].iloc[0]} | {g['months'].max()} | " + " | ".join(cells) + " |")
        sig = allr[allr["p_bh"] < 0.05]
        L += ["", f"Significant after Benjamini-Hochberg (5%, within each target and horizon): {len(sig)} of {len(allr)}."]
        if len(sig):
            L += [f"- {r['label']}: {r['target']} {r['horizon_m']}m, {r['coef_pct']:+.2f}% (adj. p {r['p_bh']:.3f})"
                  for _, r in sig.iterrows()]
        reg = mp[(mp["region"] != "All") & (mp["target"] == "excess") & (mp["horizon_m"] == 3)]
        if not reg.empty:
            L += ["", "By region, excess return over 3 months (coefficient in %):", "",
                  "| predictor | " + " | ".join(REGION_ORDER) + " |", "|---|" + "---|" * len(REGION_ORDER)]
            for xcol, g in reg.groupby("predictor", sort=False):
                cells = []
                for r_ in REGION_ORDER:
                    s = g[g["region"] == r_]
                    cells.append(f"{s['coef_pct'].iloc[0]:+.2f}{stars(s['p'].iloc[0])}" if len(s) else "")
                L.append(f"| {g['label'].iloc[0]} | " + " | ".join(cells) + " |")
        L.append("")

    oos = res.get("monthly_oos")
    if oos is not None and not oos.empty:
        cols = [(t, h) for t in TARGETS for h in HORIZONS]
        L += ["## Monthly, out of sample (expanding window, forecasts from 2020-01)", "",
              "Out-of-sample R² in % against each producer's historical mean (positive = the predictor "
              "beats the mean). Stars from the one-sided Clark-West test.", "",
              "| predictor | " + " | ".join(f"{t} {h}m" for t, h in cols) + " |", "|---|" + "---|" * len(cols)]
        for xcol, g in oos.groupby("predictor", sort=False):
            cells = []
            for t, h in cols:
                s = g[(g["target"] == t) & (g["horizon_m"] == h)]
                cells.append(f"{100 * s['oos_r2_vs_mean'].iloc[0]:+.1f}{stars(s['cw_p_one_sided'].iloc[0])}" if len(s) else "")
            L.append(f"| {g['label'].iloc[0]} | " + " | ".join(cells) + " |")
        good = oos[(oos["oos_r2_vs_mean"] > 0) & (oos["cw_p_bh"] < 0.05)]
        L += ["", f"Positive out-of-sample R² with Clark-West significant after Benjamini-Hochberg: {len(good)} of {len(oos)}."]
        L += [f"- {r['label']}: {r['target']} {r['horizon_m']}m, R² {100 * r['oos_r2_vs_mean']:+.1f}%"
              for _, r in good.iterrows()]
        L.append("")
    L += ["## Caveats", "",
          "- About 140 months; 3- and 6-month targets overlap, so they hold far fewer independent observations.",
          "- Many predictors, targets and horizons are tested: read single stars with care; the adjusted counts are the guide.",
          "- Spread levels use main or front-month contracts without roll adjustment, so a level can step at a contract switch.",
          "- Fed G.17 values on FRED are revised; early months carry some look-ahead from revisions.",
          "- The predictors are common to all producers in a region, so the pooled regression is close to a "
          "time-series regression of the average steel return; it says nothing about which producer does better.", ""]
    if errors:
        L += ["## Errors", "", "Some analyses failed; see `errors.txt`.", ""]
    (OUT / "summary.md").write_text("\n".join(L), encoding="utf-8")


def chart(panel):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    show = [c for c in ("cn_margin_hrc_level", "cn_margin_rebar_level", "us_hrc_ore_spread_level", "us_eaf_level")
            if c in panel]
    if not show:
        return
    one = panel.groupby("month")[show].median()
    one.index = pd.PeriodIndex(one.index, freq="M").to_timestamp()
    fig, axes = plt.subplots(len(show), 1, figsize=(10, 2.4 * len(show)), sharex=True)
    axes = np.atleast_1d(axes)
    for ax, c in zip(axes, show):
        ax.plot(one.index, one[c], lw=1.2)
        ax.set_title(PREDICTORS[c][0], fontsize=10)
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT / "spreads.png", dpi=120)
    plt.close(fig)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cfg, region, daily, weekly = load()
    res = {}
    res["coverage"] = step("coverage", coverage, daily)
    res["weekly_factor"] = step("weekly factor models", weekly_factor, weekly)
    res["weekly_granger"] = step("weekly Granger", weekly_granger, weekly)
    panel = step("monthly panel", monthly_panel, daily, region)
    if panel is not None:
        res["monthly_predictive"] = step("monthly predictive regressions", monthly_predictive, panel)
        res["monthly_oos"] = step("monthly out-of-sample", monthly_oos, panel)
        step("chart", chart, panel)
        panel.to_csv(OUT / "monthly_panel.csv", index=False, float_format="%.6g")
    for name, df in res.items():
        if df is not None:
            df.to_csv(OUT / f"{name}.csv", index=False, float_format="%.6g")
    write_summary(res)
    (OUT / "errors.txt").write_text("\n".join(errors) if errors else "none\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}/ ({len(errors)} failed step(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
