#!/usr/bin/env python3
"""
Stage 3: predictive models at a monthly horizon. Settings in configs/stage3.yaml; features
from data/processed/stage3/monthly_features.csv (scripts/features/build_monthly_features.py).

Design (agreed 2026-12-03):
  Target      y_excess_h1 (primary): next month's log return minus beta x regional market;
              y_raw_h1 and y_excess_h3 (3 months) secondary.
  Features    nested sets F0 market and FX; F1 + own history; F2 + steel (input returns,
              margin spreads); F3 + regime (VIX, Baa spread, term spread); F4 + valuation
              (six producers with fundamentals).
  Tiers       "all": F0-F3 on the 10 producers; "fundamentals": F3 and F4 on the six covered
              producers. Within a tier every set uses the same rows (where its largest set is
              complete), so the sets are compared on the same months and producers.
  Baselines   zero; each producer's historical mean; benchmark = SHFE HRC's 1-month return
              alone (pooled OLS with an intercept; the Stage 2b lead). The benchmark forecast
              is the same for every producer in a month, so it ranks nothing across producers.
  Models      ridge and elastic net (features clipped at the training window's 1st and 99th
              percentiles and standardised; producer dummies), random forest and LightGBM
              (shallow), and avg = mean of those that ran.
  Validation  expanding window, refit every month, a gap equal to the horizon (a row of month t
              enters training once months t+1..t+h are over). Hyperparameters chosen in the first
              forecast month and every 12 months, on the last 24 months of the training window.
              Development forecasts 2020-01 to 2024-12. The holdout (2025-01 on) runs only with
              --holdout, for the models listed in final_models.
  Measures    out-of-sample R-squared against zero and against the historical mean; MSE ratio to
              the benchmark; monthly rank correlation across producers (IC) and its t-statistic;
              hit rate; Clark-West tests against zero and against the benchmark (one-sided, on the
              monthly cross-sectional average, Newey-West lags h-1); Benjamini-Hochberg within each
              of the two families. Portfolios (primary target, tier "all"): long/short the 3
              highest against the 3 lowest forecasts on beta-hedged returns; long/flat (hold the
              producers with a positive forecast, equal weight, raw returns) against equal-weight
              buy and hold; costs 0, 10 and 25 bps per side on turnover.

Writes data/processed/stage3/ (git-ignored): predictions_<run>.csv, metrics_<run>.csv,
portfolio_<run>.csv (monthly), portfolio_stats_<run>.csv, importance_<run>.csv,
tuning_<run>.csv, summary_<run>.md, errors.txt; <run> = dev or holdout.

Needs numpy, pandas, scipy, pyyaml, scikit-learn; lightgbm optional.

Usage (from the repo root):
  python3 scripts/analysis/stage3_models.py              # development period
  python3 scripts/analysis/stage3_models.py --holdout    # once, at the end
"""
import argparse
import sys
import traceback
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import ElasticNet, Ridge

try:
    from lightgbm import LGBMRegressor
except ImportError:          # optional
    LGBMRegressor = None

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "data" / "processed" / "stage3"
CONFIG = REPO / "configs" / "stage3.yaml"
LINEAR = ("ridge", "enet")
errors = []


# ---------------------------------------------------------------- helpers

def month_index(m):
    p = pd.Period(m, "M")
    return p.year * 12 + p.month - 1


def bh(p):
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


def nw_t(x, lags):
    """t-statistic of the mean of x with Newey-West (Bartlett) variance."""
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


class Prep:
    """Clip at training percentiles, standardise; producer dummies for linear models."""

    def __init__(self, X, tickers, winsor, dummies):
        self.lo = X.quantile(winsor)
        self.hi = X.quantile(1 - winsor)
        Xc = X.clip(self.lo, self.hi, axis=1)
        self.mu, self.sd = Xc.mean(), Xc.std().replace(0, 1.0)
        self.dummies = dummies
        self.levels = sorted(set(tickers)) if dummies else []

    def __call__(self, X, tickers):
        Z = ((X.clip(self.lo, self.hi, axis=1) - self.mu) / self.sd).values
        if self.dummies and len(self.levels) > 1:
            D = np.column_stack([(np.asarray(tickers) == t).astype(float) for t in self.levels[1:]])
            Z = np.column_stack([Z, D])
        return Z


def make_model(name, params):
    if name == "ridge":
        return Ridge(alpha=params["alpha"])
    if name == "enet":
        return ElasticNet(alpha=params["alpha"], l1_ratio=params["l1_ratio"], max_iter=20000)
    if name == "rf":
        return RandomForestRegressor(n_estimators=params["n_estimators"], max_depth=params["max_depth"],
                                     min_samples_leaf=params["min_samples_leaf"], max_features=params["max_features"],
                                     random_state=0, n_jobs=-1)
    if name == "lgbm":
        return LGBMRegressor(n_estimators=params["n_estimators"], learning_rate=params["learning_rate"],
                             max_depth=params["max_depth"], num_leaves=params["num_leaves"],
                             min_child_samples=params["min_child_samples"], subsample=params["subsample"],
                             subsample_freq=1, colsample_bytree=params["colsample_bytree"],
                             reg_lambda=params["reg_lambda"], random_state=0, verbose=-1)
    raise ValueError(name)


def grid(name, spec):
    """All hyperparameter combinations: list-valued entries are tuned, scalars fixed."""
    keys = list(spec)
    combos = [{}]
    for k in keys:
        vals = spec[k] if isinstance(spec[k], list) else [spec[k]]
        combos = [{**c, k: v} for c in combos for v in vals]
    return combos


def fit_predict(name, params, Xtr, ytr, ttr, Xte, tte, winsor):
    prep = Prep(Xtr, ttr, winsor, dummies=name in LINEAR)
    m = make_model(name, params)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m.fit(prep(Xtr, ttr), ytr)
        pred = m.predict(prep(Xte, tte))
    if name in LINEAR:
        imp = np.asarray(m.coef_)[:Xtr.shape[1]]
    else:
        imp = np.asarray(m.feature_importances_, dtype=float)
        imp = imp / imp.sum() if imp.sum() > 0 else imp
    return pred, imp


# ---------------------------------------------------------------- forecasting

def model_names(cfg):
    names = [m for m in cfg["models"] if m != "lgbm" or LGBMRegressor is not None]
    return names


def run_tier(df, cfg, tier, tcfg, target, hcfg, months, tuning_log, imp_log):
    """Forecasts for one tier and target over the given forecast months."""
    h = hcfg["horizon"]
    sets_cum, cols = {}, []
    for s in cfg["feature_sets"]:
        cols = cols + cfg["feature_sets"][s]
        sets_cum[s] = list(cols)
    largest = sets_cum[tcfg["sets"][-1]]
    d = df if tcfg["producers"] == "all" else df[df.ticker.isin(tcfg["producers"])]
    d = d.dropna(subset=largest).copy()                      # common sample of the tier
    bench = cfg["benchmark"]
    rows = []
    names = model_names(cfg)
    first_dev = month_index(months[0])
    chosen = {}
    for m in months:
        mi = month_index(m)
        test = d[d.mi == mi]
        train = d[(d.mi <= mi - h) & d[target].notna()]
        if not len(test) or train.mi.nunique() < cfg["min_train_months"]:
            continue
        assert train.mi.max() <= mi - h, "training row from after the forecast date"
        ytr = train[target].values
        base = pd.DataFrame({"month": m, "ticker": test.ticker.values, "y": test[target].values})
        # baselines
        hist = train.groupby("ticker")[target].mean()
        b = np.polyfit(train[bench].values, ytr, 1)
        for name, pred in (("zero", np.zeros(len(test))),
                           ("hist_mean", test.ticker.map(hist).fillna(ytr.mean()).values),
                           ("bench_hrc", b[0] * test[bench].values + b[1])):
            rows.append(base.assign(set="-", model=name, yhat=pred))
        retune = (mi - first_dev) % cfg["tune"]["every_months"] == 0
        for s in tcfg["sets"]:
            feats = sets_cum[s]
            Xtr, Xte = train[feats], test[feats]
            preds = []
            for name in names:
                key = (s, name)
                if retune or key not in chosen:
                    chosen[key] = tune(name, cfg, train, target, feats, h)
                    tuning_log.append({"tier": tier, "target": target, "set": s, "model": name, "month": m,
                                       **{f"param_{k}": v for k, v in chosen[key].items()
                                          if isinstance(cfg["models"][name].get(k), list)}})
                try:
                    pred, imp = fit_predict(name, chosen[key], Xtr, ytr, train.ticker.values, Xte,
                                            test.ticker.values, cfg["winsor"])
                except Exception:  # noqa: BLE001
                    errors.append(f"{tier} {target} {s} {name} {m}:\n{traceback.format_exc()}")
                    continue
                preds.append(pred)
                rows.append(base.assign(set=s, model=name, yhat=pred))
                imp_log.append(pd.DataFrame({"tier": tier, "target": target, "set": s, "model": name, "month": m,
                                             "feature": feats, "importance": imp}))
            if preds:
                rows.append(base.assign(set=s, model="avg", yhat=np.mean(preds, axis=0)))
    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    if len(out):
        out.insert(0, "target", target)
        out.insert(0, "tier", tier)
    return out


def tune(name, cfg, train, target, feats, h):
    combos = grid(name, cfg["models"][name])
    if len(combos) == 1:
        return combos[0]
    last = train.mi.max()
    v0 = last - cfg["tune"]["validation_months"] + 1
    val = train[train.mi >= v0]
    inner = train[train.mi <= v0 - h]                       # gap inside the window too
    if inner.mi.nunique() < 12 or not len(val):
        return combos[len(combos) // 2]
    best, best_mse = combos[0], np.inf
    for c in combos:
        try:
            pred, _ = fit_predict(name, c, inner[feats], inner[target].values, inner.ticker.values,
                                  val[feats], val.ticker.values, cfg["winsor"])
        except Exception:  # noqa: BLE001
            continue
        mse = np.mean((val[target].values - pred) ** 2)
        if mse < best_mse:
            best, best_mse = c, mse
    return best


# ---------------------------------------------------------------- evaluation

def metrics(pred, cfg):
    out = []
    keys = ["tier", "target", "set", "model"]
    base = pred[pred.model.isin(["zero", "hist_mean", "bench_hrc"])]
    for (tier, target), g in pred.groupby(["tier", "target"]):
        h = cfg["targets"][target]["horizon"]
        ref = base[(base.tier == tier) & (base.target == target)].pivot_table(
            index=["month", "ticker"], columns="model", values="yhat")
        for (s, model), d in g.groupby(["set", "model"]):
            d = d.set_index(["month", "ticker"]).join(ref, how="inner").dropna(subset=["y", "yhat"])
            if len(d) < 30:
                continue
            e = d.y - d.yhat
            r = {"tier": tier, "target": target, "set": s, "model": model, "n": len(d),
                 "months": d.index.get_level_values(0).nunique(),
                 "first": min(d.index.get_level_values(0)), "last": max(d.index.get_level_values(0)),
                 "r2_vs_zero": 1 - np.sum(e ** 2) / np.sum(d.y ** 2),
                 "r2_vs_hist_mean": 1 - np.sum(e ** 2) / np.sum((d.y - d.hist_mean) ** 2),
                 "mse_ratio_bench": np.sum(e ** 2) / np.sum((d.y - d.bench_hrc) ** 2),
                 "hit_rate": np.mean(np.sign(d.yhat) == np.sign(d.y)) if model != "zero" else np.nan}
            # monthly rank correlation across producers
            ics = []
            for mth, x in d.groupby(level=0):
                if len(x) >= 5 and x.yhat.nunique() > 1:
                    ics.append(stats.spearmanr(x.yhat, x.y)[0])
            r["ic_mean"] = np.mean(ics) if ics else np.nan
            r["ic_t"] = nw_t(ics, h - 1)[0] if len(ics) >= 10 else np.nan
            # Clark-West against zero and against the benchmark, on monthly cross-sectional averages
            for bname, label in (("zero", "zero"), ("bench_hrc", "bench")):
                if model == bname:
                    r[f"cw_t_{label}"] = r[f"cw_p_{label}"] = np.nan
                    continue
                f = (d.y - d[bname]) ** 2 - ((d.y - d.yhat) ** 2 - (d[bname] - d.yhat) ** 2)
                fm = f.groupby(level=0).mean()
                t, _ = nw_t(fm.values, h - 1)
                r[f"cw_t_{label}"] = t
                r[f"cw_p_{label}"] = 1 - stats.norm.cdf(t) if np.isfinite(t) else np.nan
            out.append(r)
    m = pd.DataFrame(out)
    if len(m):
        cand = ~m.model.isin(["zero", "hist_mean", "bench_hrc"])
        for label in ("zero", "bench"):
            m[f"cw_p_{label}_bh"] = np.nan
            m.loc[cand, f"cw_p_{label}_bh"] = bh(m.loc[cand, f"cw_p_{label}"].values)
    return m


def max_drawdown(r):
    c = np.cumsum(r)
    return float(np.min(c - np.maximum.accumulate(c))) if len(c) else np.nan


def portfolios(pred, df, cfg):
    prim = [t for t, v in cfg["targets"].items() if v.get("primary")][0]
    p = pred[(pred.tier == "all") & (pred.target == prim)]
    raw = df.set_index(["month", "ticker"])["y_raw_h1"]
    top = cfg["portfolio"]["top_n"]
    monthly, stats_rows = [], []
    for (s, model), g in p.groupby(["set", "model"]):
        if model == "zero":
            continue
        prev_ls, prev_lf, rec = {}, {}, []
        for m, x in g.groupby("month"):
            x = x.dropna(subset=["yhat", "y"])
            if len(x) < 2 * top:
                continue
            w_ls = {}
            # the benchmark's forecast is the same for every producer up to alignment noise: no ranking
            if model != "bench_hrc" and x.yhat.nunique() > 1:
                x = x.sort_values("yhat")
                w_ls = {**{t: -1 / top for t in x.ticker.iloc[:top]}, **{t: 1 / top for t in x.ticker.iloc[-top:]}}
            pos = x[x.yhat > 0]
            w_lf = {t: 1 / len(pos) for t in pos.ticker} if len(pos) else {}
            r_ex = dict(zip(x.ticker, x.y))
            r_raw = {t: raw.get((m, t), np.nan) for t in x.ticker}
            ls = sum(w * r_ex[t] for t, w in w_ls.items()) if w_ls else np.nan
            lf = sum(w * r_raw[t] for t, w in w_lf.items()) if w_lf else 0.0
            bh_ret = np.nanmean(list(r_raw.values()))
            to_ls = sum(abs(w_ls.get(t, 0) - prev_ls.get(t, 0)) for t in set(w_ls) | set(prev_ls)) if w_ls else np.nan
            to_lf = sum(abs(w_lf.get(t, 0) - prev_lf.get(t, 0)) for t in set(w_lf) | set(prev_lf))
            rec.append({"set": s, "model": model, "month": m, "long_short": ls, "turnover_ls": to_ls,
                        "long_flat": lf, "turnover_lf": to_lf, "buy_hold": bh_ret, "exposure_lf": len(w_lf) / len(x)})
            prev_ls, prev_lf = (w_ls or prev_ls), w_lf
        if not rec:
            continue
        r = pd.DataFrame(rec)
        monthly.append(r)
        for strat, to in (("long_short", "turnover_ls"), ("long_flat", "turnover_lf"), ("buy_hold", None)):
            for c in cfg["portfolio"]["costs_bps"]:
                if strat == "buy_hold" and c:
                    continue
                ret = r[strat] - (r[to].fillna(0) * c / 1e4 if to else 0)
                ret = ret.dropna()
                if len(ret) < 12:
                    continue
                stats_rows.append({"set": s, "model": model, "strategy": strat, "cost_bps": c, "months": len(ret),
                                   "mean_ann": ret.mean() * 12, "vol_ann": ret.std() * np.sqrt(12),
                                   "sharpe": ret.mean() / ret.std() * np.sqrt(12) if ret.std() > 0 else np.nan,
                                   "max_drawdown": max_drawdown(ret.values),
                                   "turnover": r[to].mean() if to else 0.0,
                                   "exposure": r["exposure_lf"].mean() if strat == "long_flat" else np.nan})
    return (pd.concat(monthly, ignore_index=True) if monthly else pd.DataFrame()), pd.DataFrame(stats_rows)


# ---------------------------------------------------------------- report

def fmt(x, nd=3):
    if isinstance(x, (float, np.floating)):
        return "" if not np.isfinite(x) else f"{x:.{nd}f}"
    return str(x)


def md_table(df, cols, nd=3):
    L = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        L.append("| " + " | ".join(fmt(r[c], nd) for c in cols) + " |")
    return "\n".join(L)


def summary(run, met, pst, imp, cfg, months):
    L = [f"# Stage 3 ({run})", "", f"Generated by `scripts/analysis/stage3_models.py`; settings `configs/stage3.yaml`. "
         f"Forecast months {months[0]} to {months[-1]}. LightGBM: {'yes' if LGBMRegressor is not None else 'not installed, skipped'}.", "",
         "r2_vs_zero and r2_vs_hist_mean: out-of-sample R-squared; mse_ratio_bench below 1 beats the HRC benchmark; "
         "cw_p: one-sided Clark-West p-values (BH-adjusted within each family); ic: monthly rank correlation across producers.", ""]
    cols = ["set", "model", "n", "r2_vs_zero", "r2_vs_hist_mean", "mse_ratio_bench", "ic_mean", "ic_t", "hit_rate",
            "cw_p_zero", "cw_p_zero_bh", "cw_p_bench", "cw_p_bench_bh"]
    for (tier, target), g in met.groupby(["tier", "target"], sort=False):
        L += [f"## Tier {tier}, target {target}", "", md_table(g.sort_values(["set", "model"]), cols), ""]
    if len(pst):
        L += ["## Portfolios (tier all, primary target)", "",
              "long_short: top 3 minus bottom 3 forecasts, beta-hedged returns; long_flat: producers with a positive forecast, raw returns; buy_hold: equal weight.", "",
              md_table(pst[pst.cost_bps.isin([0, 10])], ["set", "model", "strategy", "cost_bps", "months", "mean_ann",
                                                         "vol_ann", "sharpe", "max_drawdown", "turnover", "exposure"]), ""]
    if len(imp):
        prim = [t for t, v in cfg["targets"].items() if v.get("primary")][0]
        top = imp[(imp.target == prim)].groupby(["tier", "set", "model", "feature"]).importance.mean().reset_index()
        L += ["## Average importance (primary target)", "",
              "Linear models: mean standardised coefficient over the refits; trees: mean share of split gain.", ""]
        for (tier, s, model), g in top.groupby(["tier", "set", "model"]):
            if s not in ("F2", "F3", "F4"):
                continue
            g = g.reindex(g.importance.abs().sort_values(ascending=False).index).head(6)
            L.append(f"- {tier} {s} {model}: " + ", ".join(f"{f} {v:+.4f}" for f, v in zip(g.feature, g.importance)))
        L.append("")
    if errors:
        L += [f"{len(errors)} fit(s) failed: see errors.txt.", ""]
    (OUT / f"summary_{run}.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Stage 3 monthly predictive models.")
    ap.add_argument("--holdout", action="store_true", help="evaluate final_models on the holdout (run once)")
    a = ap.parse_args()
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    df = pd.read_csv(OUT / "monthly_features.csv")
    df["mi"] = df.month.map(month_index)
    if a.holdout:
        if not cfg.get("final_models"):
            print("final_models in configs/stage3.yaml is empty: choose them from the development results first",
                  file=sys.stderr)
            return 1
        run = "holdout"
        last = df.dropna(subset=["y_excess_h1"]).month.max()
        months = [str(p) for p in pd.period_range(cfg["holdout"]["start"], last, freq="M")]
    else:
        run = "dev"
        months = [str(p) for p in pd.period_range(cfg["dev"]["start"], cfg["dev"]["end"], freq="M")]
        hs = cfg["holdout"]["start"]
        assert months[-1] < hs, "development months must end before the holdout"
    preds, tuning_log, imp_log = [], [], []
    for tier, tcfg in cfg["tiers"].items():
        for target, hcfg in cfg["targets"].items():
            if a.holdout and not any(f["tier"] == tier and f["target"] == target for f in cfg["final_models"]):
                continue
            print(f"...   tier {tier}, target {target}", flush=True)
            try:
                p = run_tier(df, cfg, tier, tcfg, target, hcfg, months, tuning_log, imp_log)
            except Exception:  # noqa: BLE001
                errors.append(f"{tier} {target}:\n{traceback.format_exc()}")
                continue
            if a.holdout and len(p):
                keep = p.model.isin(["zero", "hist_mean", "bench_hrc"])
                for f in cfg["final_models"]:
                    if f["tier"] == tier and f["target"] == target:
                        keep |= (p.set == f["set"]) & (p.model == f["model"])
                p = p[keep]
            preds.append(p)
    pred = pd.concat(preds, ignore_index=True)
    pred.to_csv(OUT / f"predictions_{run}.csv", index=False, float_format="%.6g")
    met = metrics(pred, cfg)
    met.to_csv(OUT / f"metrics_{run}.csv", index=False, float_format="%.6g")
    pm, pst = portfolios(pred, df, cfg)
    pm.to_csv(OUT / f"portfolio_{run}.csv", index=False, float_format="%.6g")
    pst.to_csv(OUT / f"portfolio_stats_{run}.csv", index=False, float_format="%.6g")
    imp = pd.concat(imp_log, ignore_index=True) if imp_log else pd.DataFrame()
    imp.to_csv(OUT / f"importance_{run}.csv", index=False, float_format="%.6g")
    pd.DataFrame(tuning_log).to_csv(OUT / f"tuning_{run}.csv", index=False)
    summary(run, met, pst, imp, cfg, months)
    (OUT / "errors.txt").write_text("\n\n".join(errors) if errors else "none\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}/summary_{run}.md ({len(errors)} error(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
