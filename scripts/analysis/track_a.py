#!/usr/bin/env python3
"""
Track A: next-month volatility and drawdown risk (prereg/track_a.md, configs/track_a.yaml).

Models (walk forward, monthly origins, expanding window):
  EWMA        lambda 0.94 on daily log returns, zero mean
  GJR         GJR-GARCH(1,1), Student t, constant mean, refit every month on all data to date
  HAR         log RV(t+1) on log RV(t), log mean RV(t-2..t), log mean RV(t-11..t);
              pooled over the ten producers with producer intercepts; BASKET on its own
  HARX        HAR plus the seven fixed features
Forecast for target month T is made at the last close of month T-1; a training row enters only
once its target month is complete (asserted).

Evaluation (window = development, or the test period with --test):
  primary     pooled producers: monthly mean QLIKE of HARX minus the best baseline,
              one-sided Diebold-Mariano, Newey-West lag 2; model confidence set (90%)
  secondary   per series DM (BH over 11), MSE of log volatility, baselines compared,
              drawdown logit (Brier, log loss), volatility-targeted basket and HRC tilt
  dev only    placebos (shuffled features, wrong market, release flag moved), subperiods,
              without 2020; regions and Parkinson / close-to-close targets in both runs

Reads data/processed/track_a/monthly.csv and daily_returns.csv (build_track_a.py).
Writes data/processed/track_a/: forecasts_<run>.csv, losses_<run>.csv, drawdown_<run>.csv,
economic_<run>.csv, placebo_dev.csv, summary_<run>.md, errors.txt.

Usage:
  python3 scripts/analysis/track_a.py            # development, 2017-01 to 2023-12
  python3 scripts/analysis/track_a.py --test     # once: needs best_baseline in the config
"""

from __future__ import annotations

import argparse
import sys
import traceback
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from lib import vol  # noqa: E402
from lib.stats import bh, dm_loss, mse_log, qlike  # noqa: E402
from lib.trials import log_trial  # noqa: E402

CFG = REPO / "configs" / "track_a.yaml"
PANEL_CFG = REPO / "configs" / "panel.yaml"
DATA = REPO / "data" / "processed" / "track_a"
OUT = DATA
MODELS = ["EWMA", "GJR", "HAR", "HARX"]
BASELINES = ["HAR", "EWMA", "GJR"]
BASKET = "BASKET"
HAR_COLS = ["h1", "h3", "h12"]


# --------------------------------------------------------------------------- data
def load(cfg):
    mon = pd.read_csv(DATA / "monthly.csv", parse_dates=["last_date"])
    mon["m"] = pd.PeriodIndex(mon["month"], freq="M")
    daily = pd.read_csv(DATA / "daily_returns.csv", parse_dates=["date"])
    return mon, daily


def har_table(mon, target_col="rv"):
    """Rows (series, origin month t) with HAR terms at t and the target of month t+1."""
    out = []
    for t, g in mon.sort_values("m").groupby("ticker"):
        g = g.set_index("m").copy()
        full = pd.period_range(g.index.min(), g.index.max(), freq="M")
        g = g.reindex(full)
        g["ticker"] = t
        v = g[target_col]
        g["h1"] = np.log(v)
        g["h3"] = np.log(v.rolling(3, min_periods=2).mean())
        g["h12"] = np.log(v.rolling(12, min_periods=10).mean())
        g["y_var"] = v.shift(-1)  # target: variance of month t+1
        g["dd_next"] = g["dd"].shift(-1)
        g["ret_next"] = g["ret_ft"].shift(-1)
        g["n_next"] = g["n_days"].shift(-1)
        g["target_m"] = g.index + 1
        g["origin_m"] = g.index
        out.append(g.reset_index(drop=True))
    return pd.concat(out, ignore_index=True)


# --------------------------------------------------------------------------- HAR / HARX
def onehot(tickers, names):
    """Producer dummies: one column per name, in the order given."""
    tk = np.asarray(list(tickers), dtype=object)
    return np.column_stack([(tk == n).astype(float) for n in names])


def ols_forecast(train, test, xcols, dummies):
    """OLS on log variance; returns variance forecasts exp(fit + s2/2) for the test rows."""
    mu, sd = train[xcols].mean(), train[xcols].std(ddof=0).replace(0, 1)

    def design(d):
        z = ((d[xcols] - mu) / sd).values
        if dummies:
            D = onehot(d["ticker"], dummies)
            return np.hstack([D, z])
        return np.hstack([np.ones((len(d), 1)), z])

    X, y = design(train), np.log(train["y_var"].values)
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ b
    s2 = resid @ resid / max(len(y) - X.shape[1], 1)
    return np.exp(design(test) @ b + s2 / 2)


def har_walk(tab, targets, feats, series, min_months, pooled):
    """Walk-forward HAR (feats = []) or HARX forecasts for the target months given."""
    xcols = HAR_COLS + list(feats)
    d = tab[tab.ticker.isin(series)].dropna(subset=xcols)
    dummies = sorted(series) if pooled else None
    res = []
    for T in targets:
        origin = T - 1
        train = d[(d.target_m <= origin) & d.y_var.notna() & (d.y_var > 0)]
        assert train.target_m.max() <= origin if len(train) else True, "training row from after the origin"
        if train.target_m.nunique() < min_months:
            continue
        if pooled:
            train = train[train.ticker.isin(dummies)]
        test = d[d.origin_m == origin]
        if not len(test):
            continue
        f = ols_forecast(train, test, xcols, dummies)
        res.append(pd.DataFrame({"ticker": test.ticker.values, "target_m": T, "f": f}))
    return pd.concat(res, ignore_index=True) if res else None


# --------------------------------------------------------------------------- EWMA / GJR
def ewma_forecasts(daily, mon, targets, cfg):
    lam, init = cfg["models"]["ewma_lambda"], cfg["models"]["ewma_init_days"]
    res = []
    for t, g in daily.sort_values("date").groupby("ticker"):
        g = g.dropna(subset=["ret"])
        s2 = pd.Series(vol.ewma_var(g.ret.values, lam, init), index=g.date.values)
        last = mon[mon.ticker == t].set_index("m")["last_date"]
        for T in targets:
            o = T - 1
            if o not in last.index:
                continue
            v = s2[s2.index <= last[o]]
            if len(v):
                res.append({"ticker": t, "target_m": T, "f": vol.DAYS * v.iloc[-1]})
    return pd.DataFrame(res)


def gjr_forecasts(daily, mon, targets, cfg, errors):
    from arch import arch_model

    gc = cfg["models"]["garch"]
    hdef = cfg["models"]["default_horizon_days"]
    res = []
    for t, g in daily.sort_values("date").groupby("ticker"):
        g = g.dropna(subset=["ret"])
        mt = mon[mon.ticker == t].set_index("m")
        start = None
        for T in targets:
            o = T - 1
            if o not in mt.index:
                continue
            r = 100 * g.ret[g.date <= mt.loc[o, "last_date"]].values
            n = int(mt.loc[T, "n_days"]) if T in mt.index and mt.loc[T, "n_days"] > 0 else hdef
            try:
                am = arch_model(
                    r, mean=gc["mean"], vol="GARCH", p=gc["p"], o=gc["o"], q=gc["q"], dist=gc["dist"]
                )
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    fit = am.fit(disp="off", starting_values=start, show_warning=False)
                start = fit.params.values
                path = fit.forecast(horizon=n, reindex=False).variance.values[-1]
                res.append({"ticker": t, "target_m": T, "f": vol.DAYS * path.mean() / 1e4})
            except Exception:  # noqa: BLE001  one failed fit must not stop the run
                errors.append(f"GJR {t} {T}:\n{traceback.format_exc()}")
    return pd.DataFrame(res)


# --------------------------------------------------------------------------- forecasts
def all_forecasts(tab, daily, mon, cfg, targets, errors, feats=None, target_col="rv", only=None):
    feats = cfg["features"] if feats is None else feats
    prods = cfg["producers"]
    mm = cfg["models"]
    out = {}
    if only is None or "HAR" in only:
        parts = [
            har_walk(tab, targets, [], prods, mm["har_min_train_months"], True),
            har_walk(tab, targets, [], [BASKET], mm["basket_min_train_months"], False),
        ]
        out["HAR"] = pd.concat([x for x in parts if x is not None], ignore_index=True)
    if only is None or "HARX" in only:
        parts = [
            har_walk(tab, targets, feats, prods, mm["har_min_train_months"], True),
            har_walk(tab, targets, feats, [BASKET], mm["basket_min_train_months"], False),
        ]
        out["HARX"] = pd.concat([x for x in parts if x is not None], ignore_index=True)
    if only is None or "EWMA" in only:
        out["EWMA"] = ewma_forecasts(daily, mon, targets, cfg)
    if only is None or "GJR" in only:
        out["GJR"] = gjr_forecasts(daily, mon, targets, cfg, errors)
    return out


def wide(fc, tab, targets):
    """One row per (series, target month) with the target and each model's forecast."""
    base = tab[tab.target_m.isin(targets)][["ticker", "target_m", "y_var", "dd_next", "ret_next"]]
    for k, f in fc.items():
        base = base.merge(f.rename(columns={"f": k}), on=["ticker", "target_m"], how="left")
    return base


# --------------------------------------------------------------------------- evaluation
def losses(w, models):
    L = w[["ticker", "target_m"]].copy()
    for k in models:
        L[f"qlike_{k}"] = qlike(w.y_var, w[k])
        L[f"mse_{k}"] = mse_log(np.sqrt(w.y_var), np.sqrt(w[k]))
    return L


def common(w, models):
    return w.dropna(subset=["y_var", *models])[lambda d: d.y_var > 0]


def pooled_series(L, metric, models, prods):
    """Monthly mean loss across the producers, per model."""
    p = L[L.ticker.isin(prods)]
    return p.groupby("target_m")[[f"{metric}_{k}" for k in models]].mean()


def mcs(losses_df, cfg):
    from arch.bootstrap import MCS

    ev = cfg["evaluation"]
    m = MCS(
        losses_df,
        size=ev["mcs_size"],
        reps=ev["mcs_reps"],
        block_size=ev["mcs_block"],
        method="R",
        seed=ev["seed"],
    )
    m.compute()
    return sorted(m.included), m.pvalues


# --------------------------------------------------------------------------- drawdown
def drawdown_eval(w, best, cfg, targets, errors):
    from sklearn.linear_model import LogisticRegression

    th = cfg["target"]["drawdown_threshold"]
    minm = cfg["drawdown"]["min_train_months"]
    d = w.dropna(subset=["dd_next"]).copy()
    d["event"] = (d.dd_next < th).astype(int)
    rows = []
    for T in targets:
        for grp, series in (("producers", cfg["producers"]), ("basket", [BASKET])):
            hist = d[(d.target_m <= T - 1) & d.ticker.isin(series)]
            now = d[(d.target_m == T) & d.ticker.isin(series)]
            for _, r in now.iterrows():
                h = hist[hist.ticker == r.ticker]
                row = {
                    "ticker": r.ticker,
                    "target_m": T,
                    "event": r.event,
                    "p_HIST": h.event.mean() if len(h) else np.nan,
                }
                rows.append(row)
            for model in (best, "HARX"):
                tr = hist.dropna(subset=[model])
                if tr.target_m.nunique() < minm or tr.event.nunique() < 2:
                    continue
                te = now.dropna(subset=[model])
                if not len(te):
                    continue

                def X(z, model=model, grp=grp, series=series):
                    x = 0.5 * np.log(z[model].values)[:, None]
                    if grp == "producers":
                        D = onehot(z.ticker, series)
                        return np.hstack([D, x])
                    return x

                try:
                    lr = LogisticRegression(C=1e6, fit_intercept=(grp == "basket"), max_iter=2000)
                    lr.fit(X(tr), tr.event.values)
                    p = lr.predict_proba(X(te))[:, 1]
                    for tk, pp in zip(te.ticker, p, strict=True):
                        for row in rows[::-1]:
                            if row["ticker"] == tk and row["target_m"] == T:
                                row[f"p_{model}"] = pp
                                break
                except Exception:  # noqa: BLE001
                    errors.append(f"drawdown logit {model} {grp} {T}:\n{traceback.format_exc()}")
    return pd.DataFrame(rows)


def brier(e, p):
    return (np.asarray(p) - np.asarray(e)) ** 2


def logloss(e, p):
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    e = np.asarray(e)
    return -(e * np.log(p) + (1 - e) * np.log(1 - p))


# --------------------------------------------------------------------------- economic
def economic(w, mon, best, cfg):
    """Volatility-targeted basket, monthly; returns per-month table and a summary table."""
    b = w[w.ticker == BASKET].dropna(subset=["ret_next", "EWMA", best, "HARX"]).sort_values("target_m").copy()
    bm = mon[mon.ticker == BASKET].set_index("m")
    rvol = np.sqrt(bm["rv"])
    b["target_vol"] = [rvol[rvol.index <= T - 1].median() for T in b.target_m]
    b["hrc_ret_t"] = [bm.loc[T - 1, "hrc_ret"] if T - 1 in bm.index else np.nan for T in b.target_m]
    tilt = np.where(b.hrc_ret_t > 0, 1.0, cfg["economic"]["tilt_down_factor"])
    per, summ = [], []
    for cap in cfg["economic"]["caps"]:
        strat = {"buy_and_hold": np.ones(len(b))}
        for k in dict.fromkeys(["EWMA", best, "HARX"]):
            strat[f"{k}_scaled"] = np.minimum(cap, b.target_vol / np.sqrt(b[k])).values
        strat[f"{best}_scaled_hrc_tilt"] = strat[f"{best}_scaled"] * tilt
        for name, wt in strat.items():
            dw = np.abs(np.diff(np.r_[wt[0], wt]))
            for c in cfg["economic"]["costs_bps"]:
                r = wt * b.ret_next.values - dw * c / 1e4
                eq = np.cumprod(1 + r)
                mdd = (eq / np.maximum.accumulate(eq) - 1).min()
                yr = pd.Series(r, index=[T.year for T in b.target_m])
                tv = pd.Series(b.target_vol.values, index=yr.index)
                ratio = yr.groupby(level=0).std() * np.sqrt(12) / tv.groupby(level=0).mean()
                summ.append(
                    {
                        "cap": cap,
                        "strategy": name,
                        "cost_bps": c,
                        "months": len(r),
                        "ann_return": r.mean() * 12,
                        "ann_vol": r.std(ddof=1) * np.sqrt(12),
                        "sharpe": r.mean() / r.std(ddof=1) * np.sqrt(12),
                        "max_dd": mdd,
                        "turnover_pa": dw.mean() * 12,
                        "avg_exposure": wt.mean(),
                        "vol_to_target_by_year_min": ratio.min(),
                        "vol_to_target_by_year_max": ratio.max(),
                    }
                )
            per.append(
                pd.DataFrame(
                    {
                        "cap": cap,
                        "strategy": name,
                        "target_m": b.target_m.astype(str).values,
                        "weight": wt,
                        "basket_ret": b.ret_next.values,
                    }
                )
            )
    return pd.concat(per), pd.DataFrame(summ)


# --------------------------------------------------------------------------- run
def pooled_qlike(L, model, prods):
    return pooled_series(L, "qlike", [model], prods)[f"qlike_{model}"].mean()


def run(test: bool):
    cfg = yaml.safe_load(CFG.read_text())
    pcfg = yaml.safe_load(PANEL_CFG.read_text())
    per = cfg["periods"]
    errors, S = [], {}
    mon, daily = load(cfg)
    prods = cfg["producers"]
    first = pd.Period(per["dev_start"], "M")
    if test:
        best = cfg.get("best_baseline")
        if best not in BASELINES:
            sys.exit(
                "--test needs best_baseline (HAR, EWMA or GJR) in configs/track_a.yaml, set after the dev run"
            )
        ev_lo, ev_hi = pd.Period(per["test_start"], "M"), pd.Period(per["test_end"], "M")
        run_name = "test"
    else:
        ev_lo, ev_hi = first, pd.Period(per["dev_end"], "M")
        run_name = "dev"
        assert ev_hi < pd.Period(per["test_start"], "M"), "development months must end before the test period"
    targets = list(pd.period_range(first, ev_hi, freq="M"))
    assert targets[-1] <= ev_hi
    tab = har_table(mon)
    fc = all_forecasts(tab, daily, mon, cfg, targets, errors)
    w_all = wide(fc, tab, targets)
    w_all.assign(target_m=w_all.target_m.astype(str)).to_csv(OUT / f"forecasts_{run_name}.csv", index=False)
    ev_targets = [T for T in targets if ev_lo <= T <= ev_hi]
    w = w_all[w_all.target_m.isin(ev_targets)]
    cw = common(w, MODELS)
    cw = cw[~((cw.ticker == BASKET) & (cw.target_m < pd.Period(per["basket_eval_start"], "M")))]
    L = losses(cw, MODELS)
    L.assign(target_m=L.target_m.astype(str)).to_csv(OUT / f"losses_{run_name}.csv", index=False)

    # ---- best baseline
    dev_pooled = {k: pooled_qlike(L, k, prods) for k in MODELS}
    if not test:
        best = min(BASELINES, key=lambda k: dev_pooled[k])
    S["best"] = best
    S["pooled_qlike"] = dev_pooled
    S["pooled_mse"] = {k: pooled_series(L, "mse", [k], prods)[f"mse_{k}"].mean() for k in MODELS}
    S["n_months"] = L[L.ticker.isin(prods)].target_m.nunique()
    S["n_rows"] = int(L.ticker.isin(prods).sum())
    S["window"] = (str(min(L.target_m)), str(max(L.target_m)))

    # ---- primary: pooled DM, HARX vs best
    ps = pooled_series(L, "qlike", MODELS, prods)
    d = ps["qlike_HARX"] - ps[f"qlike_{best}"]
    S["primary"] = dict(
        zip(["dm", "p", "n"], dm_loss(d.values, cfg["evaluation"]["dm_lags"]), strict=True),
        diff=d.mean(),
        rel=d.mean() / ps[f"qlike_{best}"].mean(),
    )
    try:
        inc, pv = mcs(ps.rename(columns=lambda c: c.replace("qlike_", "")), cfg)
        S["mcs_pooled"] = (inc, pv)
    except Exception:  # noqa: BLE001
        errors.append("MCS pooled:\n" + traceback.format_exc())

    # ---- basket
    Lb = L[L.ticker == BASKET].set_index("target_m")
    if len(Lb):
        S["basket_qlike"] = {k: Lb[f"qlike_{k}"].mean() for k in MODELS}
        S["basket_mse"] = {k: Lb[f"mse_{k}"].mean() for k in MODELS}
        S["basket_window"] = (str(Lb.index.min()), str(Lb.index.max()), len(Lb))
        try:
            inc, pv = mcs(
                Lb[[f"qlike_{k}" for k in MODELS]].rename(columns=lambda c: c.replace("qlike_", "")), cfg
            )
            S["mcs_basket"] = (inc, pv)
        except Exception:  # noqa: BLE001
            errors.append("MCS basket:\n" + traceback.format_exc())

    # ---- per series DM, BH over 11
    rows = []
    for t, g in L.groupby("ticker"):
        g = g.sort_values("target_m")
        stat, p, n = dm_loss((g.qlike_HARX - g[f"qlike_{best}"]).values, cfg["evaluation"]["dm_lags"])
        rows.append(
            {
                "series": t,
                "n": n,
                "qlike_HARX": g.qlike_HARX.mean(),
                f"qlike_{best}": g[f"qlike_{best}"].mean(),
                "dm": stat,
                "p": p,
            }
        )
    ser = pd.DataFrame(rows)
    ser["p_bh"] = bh(ser.p.values)
    S["series"] = ser

    # ---- baselines compared (pooled)
    pairs = []
    for a, b2 in (("HAR", "EWMA"), ("HAR", "GJR"), ("GJR", "EWMA")):
        stat, p, n = dm_loss((ps[f"qlike_{a}"] - ps[f"qlike_{b2}"]).values, cfg["evaluation"]["dm_lags"])
        pairs.append(
            {
                "model": a,
                "vs": b2,
                "diff": (ps[f"qlike_{a}"] - ps[f"qlike_{b2}"]).mean(),
                "dm": stat,
                "p_one_sided": p,
            }
        )
    S["pairs"] = pd.DataFrame(pairs)

    # ---- regions and periods
    region = {t: pcfg["producers"][t]["region"] for t in prods}
    reg = []
    for rg in ("US", "EU", "JP", "KR"):
        sub = L[L.ticker.map(region) == rg]
        reg.append({"region": rg, **{k: sub.groupby("target_m")[f"qlike_{k}"].mean().mean() for k in MODELS}})
    S["regions"] = pd.DataFrame(reg)
    if not test:
        sp = []
        for name, (a, b2) in cfg["subperiods"].items():
            sub = ps[(ps.index >= pd.Period(a, "M")) & (ps.index <= pd.Period(b2, "M"))]
            sp.append({"period": name, "months": len(sub), **{k: sub[f"qlike_{k}"].mean() for k in MODELS}})
        sub = ps[[T.year != 2020 for T in ps.index]]
        sp.append(
            {"period": "without 2020", "months": len(sub), **{k: sub[f"qlike_{k}"].mean() for k in MODELS}}
        )
        S["subperiods"] = pd.DataFrame(sp)

    # ---- alternative realised-variance targets (MSE of log vol; HAR and HARX refit on them)
    alt = []
    for col in ("rv_pk", "rv_cc"):
        try:
            tab2 = har_table(mon, col)
            fc2 = all_forecasts(tab2, daily, mon, cfg, targets, errors, only=["HAR", "HARX"])
            fc2["EWMA"], fc2["GJR"] = fc["EWMA"], fc["GJR"]
            w2 = common(wide(fc2, tab2, ev_targets), MODELS)
            L2 = losses(w2[w2.ticker.isin(prods)], MODELS)
            alt.append(
                {
                    "target": col,
                    **{k: pooled_series(L2, "mse", [k], prods)[f"mse_{k}"].mean() for k in MODELS},
                }
            )
        except Exception:  # noqa: BLE001
            errors.append(f"alternative target {col}:\n{traceback.format_exc()}")
    S["alt"] = pd.DataFrame(alt)

    # ---- drawdown
    try:
        dd = drawdown_eval(w_all, best, cfg, targets, errors)
        dd = dd[dd.target_m.isin(ev_targets)].dropna(subset=["p_HIST", f"p_{best}", "p_HARX"])
        dd = dd[~((dd.ticker == BASKET) & (dd.target_m < pd.Period(per["basket_drawdown_start"], "M")))]
        dd.assign(target_m=dd.target_m.astype(str)).to_csv(OUT / f"drawdown_{run_name}.csv", index=False)
        S["dd"] = drawdown_summary(dd, best, cfg)
    except Exception:  # noqa: BLE001
        errors.append("drawdown:\n" + traceback.format_exc())

    # ---- economic
    try:
        ev_w = w_all[w_all.target_m.isin(ev_targets)]
        ev_w = ev_w[ev_w.target_m >= pd.Period(per["basket_eval_start"], "M")]
        per_m, summ = economic(ev_w, mon, best, cfg)
        per_m.to_csv(OUT / f"economic_{run_name}_monthly.csv", index=False)
        summ.to_csv(OUT / f"economic_{run_name}.csv", index=False)
        S["econ"] = summ
    except Exception:  # noqa: BLE001
        errors.append("economic:\n" + traceback.format_exc())

    # ---- placebos (development only)
    if not test:
        try:
            S["placebo"] = placebos(tab, cfg, targets, ev_targets, L, best, ps, errors)
            S["placebo"]["table"].to_csv(OUT / "placebo_dev.csv", index=False)
        except Exception:  # noqa: BLE001
            errors.append("placebos:\n" + traceback.format_exc())

    (OUT / f"summary_{run_name}.md").write_text(summary(S, cfg, run_name, test), encoding="utf-8")
    (OUT / "errors.txt").write_text("\n\n".join(errors) if errors else "none\n", encoding="utf-8")
    pr = S["primary"]
    log_trial(
        "A",
        "track_a.py",
        run_name,
        cfg,
        n_variants=len(MODELS),
        primary_metric="pooled QLIKE, HARX minus best baseline",
        primary_value=round(float(pr["diff"]), 6),
        notes=f"best={best}; DM={pr['dm']:.2f}; p={pr['p']:.3f}; months={pr['n']}; "
        f"also drawdown logit (3), economic strategies (5 x 2 caps), placebos",
    )
    print(
        f"{run_name}: best baseline {best}; HARX minus best pooled QLIKE {pr['diff']:+.4f} "
        f"({pr['rel']:+.1%}), DM {pr['dm']:.2f}, p {pr['p']:.3f}; {len(errors)} error(s)"
    )


def drawdown_summary(dd, best, cfg):
    rows = []
    groups = [("pooled producers", dd[dd.ticker != BASKET])] + [(t, g) for t, g in dd.groupby("ticker")]
    for name, g in groups:
        r = {"series": name, "n": len(g), "events": int(g.event.sum())}
        for k in ("HIST", best, "HARX"):
            r[f"brier_{k}"] = brier(g.event, g[f"p_{k}"]).mean()
            r[f"logloss_{k}"] = logloss(g.event, g[f"p_{k}"]).mean()
        if name != "pooled producers":
            gg = g.sort_values("target_m")
            _, p, _ = dm_loss(
                brier(gg.event, gg.p_HARX) - brier(gg.event, gg.p_HIST), cfg["evaluation"]["dm_lags"]
            )
            r["p_HARX_vs_HIST"] = p
        rows.append(r)
    out = pd.DataFrame(rows)
    m = out.series != "pooled producers"
    out.loc[m, "p_bh"] = bh(out.loc[m, "p_HARX_vs_HIST"].values)
    pp = dd[dd.ticker != BASKET]
    bins = pd.cut(pp.p_HARX, [0, 0.1, 0.2, 0.4, 1.0], include_lowest=True)
    rel = pp.groupby(bins, observed=True).agg(
        n=("event", "size"), mean_p=("p_HARX", "mean"), rate=("event", "mean")
    )
    return {"table": out, "reliability": rel}


def placebos(tab, cfg, targets, ev_targets, L, best, ps, errors):
    prods = cfg["producers"]
    feats = cfg["features"]
    mm = cfg["models"]
    keys = set(zip(L[L.ticker.isin(prods)].ticker, L[L.ticker.isin(prods)].target_m, strict=True))

    def pooled_q(fc):
        f = fc[fc.target_m.isin(ev_targets)]
        f = f[[k in keys for k in zip(f.ticker, f.target_m, strict=True)]]
        y = (
            tab.set_index(["ticker", "target_m"])
            .loc[list(zip(f.ticker, f.target_m, strict=True)), "y_var"]
            .values
        )
        q = pd.Series(qlike(y, f.f.values), index=f.target_m.to_numpy())
        return q.groupby(level=0).mean().mean(), len(f)

    def harx(t2, fl):
        return har_walk(t2, targets, fl, prods, mm["har_min_train_months"], True)

    base_q = ps[f"qlike_{best}"].mean()
    real_q, _ = pooled_q(harx(tab, feats))
    real_gain = base_q - real_q
    rows = [{"test": "real HARX", "pooled_qlike": real_q, "gain_vs_best": real_gain}]

    # placebo 1: features permuted across months, same permutation for all producers
    rng = np.random.default_rng(cfg["evaluation"]["seed"])
    months = np.array(sorted(tab.origin_m.unique()))
    fx = tab.set_index(["ticker", "origin_m"])[feats]
    gains = []
    for _ in range(cfg["placebo"]["permutations"]):
        perm = dict(zip(months, rng.permutation(months), strict=True))
        t2 = tab.copy()
        src = list(zip(t2.ticker, t2.origin_m.map(perm), strict=True))
        t2[feats] = fx.reindex(src).values
        q, n = pooled_q(harx(t2, feats))
        gains.append(base_q - q)
    gains = np.array(gains)
    pct = (gains >= real_gain).mean()
    rows.append(
        {
            "test": "placebo 1: shuffled features (95th percentile of gains)",
            "gain_vs_best": np.quantile(gains, 0.95),
            "share_of_placebos_at_or_above_real": pct,
        }
    )

    # placebo 2: wrong market; gain from feature 1 = QLIKE without it minus QLIKE with it
    no1 = [f for f in feats if f != "idx_rv"]
    q_no1, _ = pooled_q(harx(tab, no1))
    t2 = tab.copy()
    market = yaml.safe_load(PANEL_CFG.read_text())["producers"]
    wrong = cfg["placebo"]["wrong_market"]
    for t in prods:
        m = t2.ticker == t
        t2.loc[m, "idx_rv"] = t2.loc[m, f"idx_rv__{wrong[market[t]['market']]}"]
    q_wrong, _ = pooled_q(harx(t2, feats))
    rows.append({"test": "feature 1 gain, own market", "gain": q_no1 - real_q})
    rows.append({"test": "placebo 2: feature 1 gain, wrong market", "gain": q_no1 - q_wrong})

    # placebo 3: release flag moved one month later
    no7 = [f for f in feats if f != "release"]
    q_no7, _ = pooled_q(harx(tab, no7))
    t3 = tab.copy()
    t3["release"] = t3["release_lag1"]
    q_lag, _ = pooled_q(harx(t3, feats))
    rows.append({"test": "feature 7 gain, release flag", "gain": q_no7 - real_q})
    rows.append({"test": "placebo 3: feature 7 gain, flag one month later", "gain": q_no7 - q_lag})
    return {"table": pd.DataFrame(rows), "pct": pct, "real_gain": real_gain}


# --------------------------------------------------------------------------- report
def fmt(df, nd=4):
    """Markdown table without extra dependencies."""
    if not len(df):
        return "(none)"

    def cell(v):
        if isinstance(v, (float, np.floating)):
            return "" if np.isnan(v) else f"{v:.{nd}f}"
        return str(v)

    head = "| " + " | ".join(map(str, df.columns)) + " |"
    sep = "|" + "---|" * len(df.columns)
    body = ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join([head, sep, *body])


def summary(S, cfg, run_name, test):
    best = S["best"]
    pr = S["primary"]
    L = [f"# Track A: {'test period (run once)' if test else 'development'} results", ""]
    L.append(
        f"Window {S['window'][0]} to {S['window'][1]}: {S['n_months']} months, "
        f"{S['n_rows']} producer-months (common sample, all four models). "
        "Forecasts made at the last close of the month before."
    )
    how = "from the config, chosen on development" if test else "rule: lowest pooled QLIKE of HAR, EWMA, GJR"
    L += [
        "",
        f"Best baseline ({how}): **{best}**.",
        "",
    ]
    L += [
        "## Primary: pooled producers, QLIKE",
        "",
        "| model | pooled QLIKE | pooled MSE of log vol |",
        "|---|---|---|",
    ]
    L += [f"| {k} | {S['pooled_qlike'][k]:.4f} | {S['pooled_mse'][k]:.4f} |" for k in MODELS]
    L += [
        "",
        f"HARX minus {best}: {pr['diff']:+.4f} ({pr['rel']:+.1%} of {best}'s loss); "
        f"one-sided DM {pr['dm']:.2f}, p {pr['p']:.3f}, {pr['n']} months.",
    ]
    if "mcs_pooled" in S:
        L.append(f"90% model confidence set (pooled): {', '.join(S['mcs_pooled'][0])}.")
    if test:
        sup = pr["p"] < 0.05 and "HARX" in S.get("mcs_pooled", ([],))[0] and pr["diff"] < 0
        verdict = "supported" if sup else ("consistent but unproven" if pr["diff"] < 0 else "not supported")
        L.append(f"**Decision rule: {verdict}.**")
    if "basket_qlike" in S:
        bw = S["basket_window"]
        L += [
            "",
            f"## Basket ({bw[0]} to {bw[1]}, {bw[2]} months)",
            "",
            "| model | QLIKE | MSE of log vol |",
            "|---|---|---|",
        ]
        L += [f"| {k} | {S['basket_qlike'][k]:.4f} | {S['basket_mse'][k]:.4f} |" for k in MODELS]
        if "mcs_basket" in S:
            L.append(f"\n90% model confidence set (basket): {', '.join(S['mcs_basket'][0])}.")
        L.append(
            "\nNote: EWMA and GJR on the basket use daily basket returns without the lag correction that the "
            "basket target has, so they are biased down there (prereg as written)."
        )
    L += ["", f"## Per series: HARX vs {best} (Benjamini-Hochberg over 11)", "", fmt(S["series"])]
    L += [
        "",
        "## Baselines compared (pooled, QLIKE difference, one-sided p for the first model lower)",
        "",
        fmt(S["pairs"]),
    ]
    L += ["", "## Regions (pooled QLIKE)", "", fmt(S["regions"])]
    if "subperiods" in S:
        L += ["", "## Subperiods (pooled QLIKE)", "", fmt(S["subperiods"])]
    L += ["", "## Alternative targets (pooled MSE of log vol; HAR and HARX refit on each)", "", fmt(S["alt"])]
    if "dd" in S:
        th = cfg["target"]["drawdown_threshold"]
        L += [
            "",
            f"## Drawdown worse than {th:.0%} within the month (secondary)",
            "",
            fmt(S["dd"]["table"]),
            "",
            "Reliability, pooled producers, HARX logit:",
            "",
            fmt(S["dd"]["reliability"].reset_index().astype({"p_HARX": str}), 3),
        ]
    if "econ" in S:
        e = S["econ"]
        c = cfg["economic"]["primary_cost_bps"]
        e = e[e.cost_bps == c].drop(columns="cost_bps")
        L += [
            "",
            f"## Volatility-targeted basket, {c} bps per side (descriptive)",
            "",
            "Target = expanding median of the basket's realised volatility; trades at the first close "
            "of each month; costs on changes in exposure. Other costs in economic_<run>.csv.",
            "",
            fmt(e, 3),
        ]
    if "placebo" in S:
        L += ["", "## Placebos (pooled producers)", "", fmt(S["placebo"]["table"])]
        L.append(
            "\nShare of shuffled-feature placebos with a gain at or above the real one: "
            f"{S['placebo']['pct']:.3f} (must be below 0.05)."
        )
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Track A risk forecasting.")
    ap.add_argument("--test", action="store_true", help="evaluate the test period (run once)")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    run(a.test)


if __name__ == "__main__":
    main()
