#!/usr/bin/env python3
"""
Stage 2: explanatory econometrics of steel producers' returns on their inputs.

Reads the Stage 0 panels (run scripts/features/build_panel.py first) and writes
data/processed/stage2/ (git-ignored, rebuilt each run):

  factor_betas.csv     per producer: OLS of the weekly (and daily) return on the regional
                       market, local FX and the inputs, Newey-West (HAC) standard errors.
                       Specs: base (market, FX), core (+ iron ore, HRC, Brent, Dalian coking
                       coal), extended (core + Warrior Met Coal, Sims, BDRY; from 2018-03).
                       Includes R-squared, the R-squared gain over base and a joint HAC Wald
                       test that all input betas are zero.
  panel_betas.csv      pooled weekly regression with producer fixed effects, every slope
                       allowed to differ by region, errors clustered by week (linearmodels)
  panel_equality.csv   Wald test per input that the four regional betas are equal
  rolling_betas.csv    104-week rolling betas of the core spec, per producer
  granger.csv          does last week's input move help predict this week's share return,
                       beyond the share's and the market's own past (and the reverse)?
                       HAC Wald tests at 1 and 4 lags, Benjamini-Hochberg adjusted
  cointegration.csv    Engle-Granger tests on weekly log levels (producer price vs inputs,
                       with and without the market index) and Johansen trace tests
  var_irf.csv          per region, a VAR of [input, market, region's average steel return]:
                       orthogonalised impulse responses of steel returns to a one-standard-
                       deviation input shock, 0-8 weeks, cumulative, with 90% bands
  errors.txt           any analysis that failed, with its message (the others still run)
  summary.md           main results in readable form
  *.png                charts

Alignment: contemporaneous regressions use the panel's overlap returns (<series>__ret);
Granger tests use the strict "known" returns (<series>__ret_known) for the lagged inputs.

Usage (from the repo root):
  pip install -r requirements-analysis.txt
  python3 scripts/analysis/stage2_econometrics.py
"""
import sys
import traceback
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

import statsmodels.api as sm
from statsmodels.regression.rolling import RollingOLS
from statsmodels.stats.multitest import multipletests
from statsmodels.tsa.api import VAR
from statsmodels.tsa.stattools import coint
from statsmodels.tsa.vector_ar.vecm import coint_johansen

REPO = Path(__file__).resolve().parents[2]
PROCESSED = REPO / "data" / "processed"
OUT = PROCESSED / "stage2"
CONFIG = REPO / "configs" / "panel.yaml"

CORE = {"ore": "iron_ore_futures", "hrc": "us_hrc_futures", "brent": "brent_spot", "dce": "coking_coal_dce"}
EXTRA = {"hcc": "met_coal_hcc", "sims": "scrap_sims", "bdry": "freight_bdry"}
LABEL = {"mkt": "Market", "fx": "Local FX per USD", "ore": "Iron ore", "hrc": "HRC", "brent": "Brent oil",
         "dce": "Coking coal (DCE)", "hcc": "Met-coal miner (HCC)", "sims": "Scrap recycler (Sims)",
         "bdry": "Freight (BDRY)"}
EXTENDED_START = "2018-03-29"          # first full week of BDRY
ROLL_WEEKS = 104
GRANGER_LAGS = (1, 4)
IRF_HORIZON = 8
REGION_ORDER = ["US", "EU", "JP", "KR"]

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


# --------------------------------------------------------------------------- data

def load():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    region = {t: p["region"] for t, p in cfg["producers"].items()}
    market_series = {t: p["market"] for t, p in cfg["producers"].items()}
    daily = pd.read_csv(PROCESSED / "panel_daily.csv", parse_dates=["date"])
    weekly = pd.read_csv(PROCESSED / "panel_weekly.csv", parse_dates=["date", "week_end"])
    return cfg, region, market_series, daily, weekly


def design(g, keys, known=False):
    """Regressor frame with short names: mkt, fx (if the listing has one) and the inputs."""
    suffix = "__ret_known" if known else "__ret"
    X = pd.DataFrame({"mkt": g["mkt" + suffix]}, index=g.index)
    if g["fx_local" + suffix].notna().any():
        X["fx"] = g["fx_local" + suffix]
    for k in keys:
        X[k] = g[{**CORE, **EXTRA}[k] + suffix]
    return X


# --------------------------------------------------------------------------- 1. factor regressions

def factor_regressions(panel, freq):
    specs = {"base": [], "core": list(CORE), "extended": list(CORE) + list(EXTRA)}
    rows = []
    for t, g in panel.groupby("ticker", sort=False):
        g = g.sort_values("date")
        base_r2 = {}
        for spec, keys in specs.items():
            gg = g[g["date"] >= EXTENDED_START] if spec == "extended" else g
            X = design(gg, keys)
            d = pd.concat([gg["ret"].rename("y"), X], axis=1).dropna()
            if len(d) < 100:
                continue
            Xc = sm.add_constant(d.drop(columns="y"))
            L = nw_lags(len(d))
            res = sm.OLS(d["y"], Xc).fit(cov_type="HAC", cov_kwds={"maxlags": L})
            # R-squared of the matching base model on the same rows
            base_cols = [c for c in ["mkt", "fx"] if c in Xc]
            r2_base = sm.OLS(d["y"], sm.add_constant(d[base_cols])).fit().rsquared
            wald_p = np.nan
            if keys:
                R = np.zeros((len(keys), Xc.shape[1]))
                for i, k in enumerate(keys):
                    R[i, list(Xc.columns).index(k)] = 1.0
                w = res.wald_test(R, scalar=True)
                wald_p = float(np.squeeze(w.pvalue))
            for var in Xc.columns:
                if var == "const":
                    continue
                rows.append({"freq": freq, "ticker": t, "spec": spec, "var": var, "label": LABEL[var],
                             "beta": res.params[var], "se": res.bse[var], "t": res.tvalues[var],
                             "p": res.pvalues[var], "n": int(res.nobs), "r2": res.rsquared,
                             "r2_base": r2_base, "r2_gain": res.rsquared - r2_base,
                             "inputs_joint_p": wald_p, "hac_lags": L,
                             "start": gg.loc[d.index, "date"].min().date()})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- 2. pooled panel

def panel_regions(weekly, region):
    from linearmodels.panel import PanelOLS

    keys = list(CORE)
    w = weekly.copy()
    w["region"] = w["ticker"].map(region)
    cols = {"y": w["ret"]}
    for r in REGION_ORDER:
        D = (w["region"] == r).astype(float)
        cols[f"mkt_{r}"] = w["mkt__ret"] * D
        if r != "US":
            cols[f"fx_{r}"] = w["fx_local__ret"].fillna(0.0) * D       # USD listings (MT) contribute 0
        for k in keys:
            cols[f"{k}_{r}"] = w[CORE[k] + "__ret"] * D
    df = pd.DataFrame(cols)
    df["ticker"], df["week"] = w["ticker"], w["week_end"]
    needed = ["y", "mkt__ret"] + [CORE[k] + "__ret" for k in keys]
    ok = w[needed[1:]].notna().all(axis=1) & w["ret"].notna()
    df = df[ok].set_index(["ticker", "week"])
    y, X = df["y"], df.drop(columns="y")
    res = PanelOLS(y, X, entity_effects=True).fit(cov_type="clustered", cluster_time=True)

    betas = []
    for c in X.columns:
        var, r = c.rsplit("_", 1)
        betas.append({"var": var, "label": LABEL[var], "region": r, "beta": res.params[c], "se": res.std_errors[c],
                      "t": res.tstats[c], "p": res.pvalues[c], "n": int(res.nobs)})
    tests = []
    names = list(X.columns)
    for k in keys:
        idx = [names.index(f"{k}_{r}") for r in REGION_ORDER]
        R = np.zeros((len(idx) - 1, len(names)))
        for i in range(1, len(idx)):
            R[i - 1, idx[0]], R[i - 1, idx[i]] = 1.0, -1.0
        wt = res.wald_test(R, np.zeros(len(idx) - 1))
        tests.append({"var": k, "label": LABEL[k], "hypothesis": "beta equal in US, EU, JP and KR",
                      "stat": float(wt.stat), "df": int(wt.df), "p": float(wt.pval)})
    return pd.DataFrame(betas), pd.DataFrame(tests)


# --------------------------------------------------------------------------- 3. rolling betas

def rolling_betas(weekly):
    out = []
    for t, g in weekly.groupby("ticker", sort=False):
        g = g.sort_values("date")
        X = design(g, list(CORE))
        d = pd.concat([g[["date", "ret"]], X], axis=1).dropna().reset_index(drop=True)
        if len(d) < ROLL_WEEKS + 10:
            continue
        Xc = sm.add_constant(d.drop(columns=["date", "ret"]))
        res = RollingOLS(d["ret"], Xc, window=ROLL_WEEKS).fit(cov_type="HCCM")
        params, bse = res.params, res.bse
        for k in CORE:
            out.append(pd.DataFrame({"date": d["date"], "ticker": t, "var": k, "label": LABEL[k],
                                     "beta": params[k].to_numpy(), "se": bse[k].to_numpy()}))
    r = pd.concat(out, ignore_index=True)
    return r.dropna(subset=["beta"])


# --------------------------------------------------------------------------- 4. Granger

def granger(weekly):
    rows = []
    keys = list(CORE) + list(EXTRA)
    for t, g in weekly.groupby("ticker", sort=False):
        g = g.sort_values("date").reset_index(drop=True)
        y = g["ret"]
        m = g["mkt__ret_known"]
        for k in keys:
            x = g[{**CORE, **EXTRA}[k] + "__ret_known"]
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
                    Xc = sm.add_constant(d.drop(columns="dep"))
                    res = sm.OLS(d["dep"], Xc).fit(cov_type="HAC", cov_kwds={"maxlags": nw_lags(len(d))})
                    names = list(Xc.columns)
                    R = np.zeros((p, len(names)))
                    for j in range(1, p + 1):
                        R[j - 1, names.index(f"oth_l{j}")] = 1.0
                    w = res.wald_test(R, scalar=True)
                    rows.append({"ticker": t, "input": LABEL[k], "direction": direction, "lags": p,
                                 "n": int(res.nobs), "stat": float(np.squeeze(w.statistic)),
                                 "p": float(np.squeeze(w.pvalue)),
                                 "sum_of_lag_coefs": float(sum(res.params[f"oth_l{j}"] for j in range(1, p + 1)))})
    df = pd.DataFrame(rows)
    df["p_bh"] = np.nan
    for (direction, lags), idx in df.groupby(["direction", "lags"]).groups.items():
        df.loc[idx, "p_bh"] = multipletests(df.loc[idx, "p"], method="fdr_bh")[1]
    return df


# --------------------------------------------------------------------------- 5. cointegration

def weekly_levels(daily, market_series):
    """Last trading day of each week: log price, input levels, own market index level."""
    d = daily.copy()
    d["week"] = d["date"].dt.to_period("W-WED")
    d["lp"] = np.log(d["px"])
    lvl_cols = [CORE[k] + "__lvl" for k in CORE]
    d["mkt_lvl"] = np.nan
    for t, s in market_series.items():
        m = d["ticker"] == t
        if f"{s}__lvl" in d:
            d.loc[m, "mkt_lvl"] = d.loc[m, f"{s}__lvl"]
    last = d.sort_values("date").groupby(["ticker", "week"]).last().reset_index()
    return last[["ticker", "week", "date", "lp", "mkt_lvl"] + lvl_cols]


def cointegration(levels):
    rows = []
    for t, g in levels.groupby("ticker", sort=False):
        g = g.sort_values("date")
        specs = {f"{LABEL[k]} only": [CORE[k] + "__lvl"] for k in CORE}
        specs.update({f"market + {LABEL[k]}": ["mkt_lvl", CORE[k] + "__lvl"] for k in CORE})
        specs["market + all four inputs"] = ["mkt_lvl"] + [CORE[k] + "__lvl" for k in CORE]
        for name, cols in specs.items():
            d = g[["lp"] + cols].dropna()
            if len(d) < 150:
                continue
            stat, pval, crit = coint(d["lp"], d[cols], trend="c", autolag="aic")
            fit = sm.OLS(d["lp"], sm.add_constant(d[cols])).fit()
            e = fit.resid.to_numpy()
            phi = np.corrcoef(e[1:], e[:-1])[0, 1]
            half_life = -np.log(2) / np.log(phi) if 0 < phi < 1 else np.nan
            rows.append({"ticker": t, "test": "Engle-Granger", "spec": name, "n": len(d),
                         "stat": stat, "p": pval, "cv5": crit[1], "cointegrated_5pct": bool(pval < 0.05),
                         "half_life_weeks": half_life,
                         **{f"coef_{c}": fit.params[c] for c in cols}})
        cols = ["lp", "mkt_lvl"] + [CORE[k] + "__lvl" for k in CORE]
        d = g[cols].dropna()
        if len(d) >= 150:
            jo = coint_johansen(d.to_numpy(), det_order=0, k_ar_diff=1)
            n_vec = 0                       # rank: count leading trace statistics above their 5% value
            while n_vec < len(cols) and jo.lr1[n_vec] > jo.cvt[n_vec, 1]:
                n_vec += 1
            rows.append({"ticker": t, "test": "Johansen trace", "spec": "price, market, four inputs", "n": len(d),
                         "stat": float(jo.lr1[0]), "p": np.nan, "cv5": float(jo.cvt[0, 1]),
                         "cointegrated_5pct": n_vec > 0, "n_vectors_5pct": n_vec})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- 6. VAR impulse responses

def var_irf(weekly, region):
    w = weekly.copy()
    w["region"] = w["ticker"].map(region)
    rows = []
    for r in REGION_ORDER:
        g = w[w["region"] == r]
        for k in CORE:
            col = CORE[k] + "__ret"
            agg = g.groupby("week_end").agg(inp=(col, "mean"), mkt=("mkt__ret", "mean"), steel=("ret", "mean"),
                                            n=("ret", "count"))
            agg = agg[agg["n"] == g["ticker"].nunique()].drop(columns="n").dropna()
            if len(agg) < 150:
                continue
            model = VAR(agg[["inp", "mkt", "steel"]])
            p = max(1, int(model.select_order(4).bic))
            res = model.fit(p)
            irf = res.irf(IRF_HORIZON)
            resp = irf.orth_irfs[:, 2, 0]
            cum = irf.orth_cum_effects[:, 2, 0]
            se = irf.stderr(orth=True)[:, 2, 0]
            cse = irf.cum_effect_stderr(orth=True)[:, 2, 0]
            shock = float(np.sqrt(np.asarray(res.sigma_u)[0, 0]))
            for h in range(IRF_HORIZON + 1):
                rows.append({"region": r, "input": LABEL[k], "lags": p, "h": h, "shock_sd": shock,
                             "irf": resp[h], "irf_lo": resp[h] - 1.645 * se[h], "irf_hi": resp[h] + 1.645 * se[h],
                             "cum": cum[h], "cum_lo": cum[h] - 1.645 * cse[h], "cum_hi": cum[h] + 1.645 * cse[h]})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- outputs

def fmt_table(df, index, columns, values, fmt="{:+.2f}", aggfunc="mean"):
    p = df.pivot_table(index=index, columns=columns, values=values, sort=False, aggfunc=aggfunc)
    head = "| " + " | ".join([index] + [str(c) for c in p.columns]) + " |"
    sep = "|" + "---|" * (len(p.columns) + 1)
    body = ["| " + " | ".join([str(i)] + ["" if pd.isna(v) else fmt.format(v) for v in row]) + " |"
            for i, row in zip(p.index, p.to_numpy())]
    return [head, sep] + body


def stars(p):
    return "***" if p < 0.01 else "**" if p < 0.05 else "*" if p < 0.10 else ""


def write_summary(res):
    L = ["# Stage 2: explanatory econometrics", "",
         "Generated by `scripts/analysis/stage2_econometrics.py` from the Stage 0 panels. Weekly returns "
         "(weeks ending Wednesday) unless stated. Betas are elasticities: a beta of 0.20 means a 1% input "
         "move goes with a 0.20% share move, holding the market and FX fixed. Stars: * 10%, ** 5%, *** 1% "
         "(Newey-West standard errors).", ""]
    fb = res.get("factor")
    if fb is not None and len(fb):
        core = fb[(fb["freq"] == "weekly") & (fb["spec"] == "core")].copy()
        core["cell"] = core.apply(lambda r: f"{r['beta']:+.2f}{stars(r['p'])}", axis=1)
        p = core.pivot_table(index="ticker", columns="var", values="cell", aggfunc="first", sort=False)
        cols = [c for c in ["mkt", "fx", "ore", "hrc", "brent", "dce"] if c in p.columns]
        L += ["## Core factor model, weekly, by producer", "",
              "| ticker | " + " | ".join(LABEL[c] for c in cols) + " | R² base | R² core | inputs joint p |",
              "|---|" + "---|" * (len(cols) + 3)]
        meta = core.groupby("ticker", sort=False)[["r2_base", "r2", "inputs_joint_p"]].first()
        for t in p.index:
            m = meta.loc[t]
            L.append(f"| {t} | " + " | ".join(str(p.loc[t, c]) if pd.notna(p.loc[t, c]) else "" for c in cols)
                     + f" | {m['r2_base']:.2f} | {m['r2']:.2f} | {m['inputs_joint_p']:.3f} |")
        ext = fb[(fb["freq"] == "weekly") & (fb["spec"] == "extended")].copy()
        if len(ext):
            ext["cell"] = ext.apply(lambda r: f"{r['beta']:+.2f}{stars(r['p'])}", axis=1)
            p2 = ext.pivot_table(index="ticker", columns="var", values="cell", aggfunc="first", sort=False)
            cols2 = [c for c in ["ore", "hrc", "brent", "dce", "hcc", "sims", "bdry"] if c in p2.columns]
            meta2 = ext.groupby("ticker", sort=False)[["r2", "r2_gain"]].first()
            L += ["", f"## Extended model (adds the share-price stand-ins), weekly from {EXTENDED_START}", "",
                  "| ticker | " + " | ".join(LABEL[c] for c in cols2) + " | R² | R² gain over base |",
                  "|---|" + "---|" * (len(cols2) + 2)]
            for t in p2.index:
                L.append(f"| {t} | " + " | ".join(str(p2.loc[t, c]) if pd.notna(p2.loc[t, c]) else "" for c in cols2)
                         + f" | {meta2.loc[t, 'r2']:.2f} | {meta2.loc[t, 'r2_gain']:+.2f} |")
        dly = fb[(fb["freq"] == "daily") & (fb["spec"] == "core") & fb["var"].isin(list(CORE))]
        if len(dly):
            L += ["", "## Core model, daily (robustness), betas", ""]
            L += fmt_table(dly, "ticker", "label", "beta")
    pb, pe = res.get("panel_betas"), res.get("panel_equality")
    if pb is not None and len(pb):
        L += ["", "## Pooled panel: regional betas (producer fixed effects, errors clustered by week)", ""]
        pb = pb.copy()
        pb["cell"] = pb.apply(lambda r: f"{r['beta']:+.2f}{stars(r['p'])}", axis=1)
        L += fmt_table(pb[pb["var"].isin(list(CORE) + ["mkt", "fx"])], "label", "region", "cell", fmt="{}",
                       aggfunc="first")
        if pe is not None and len(pe):
            L += ["", "Are the regional betas equal? (Wald test, H0: same beta in all four regions)", "",
                  "| input | chi² | df | p |", "|---|---|---|---|"]
            for _, r in pe.iterrows():
                L.append(f"| {r['label']} | {r['stat']:.1f} | {r['df']} | {r['p']:.3f} |")
    gr = res.get("granger")
    if gr is not None and len(gr):
        L += ["", "## Granger causality (weekly; strict 'known' alignment; Benjamini-Hochberg adjusted)", "",
              "Number of producers (of 10) where past moves help predict, adjusted p < 0.05:", "",
              "| input | input → share, 1 lag | input → share, 4 lags | share → input, 1 lag | share → input, 4 lags |",
              "|---|---|---|---|---|"]
        for inp in gr["input"].unique():
            cells = []
            for direction in ("input -> share", "share -> input"):
                for p in GRANGER_LAGS:
                    s = gr[(gr["input"] == inp) & (gr["direction"] == direction) & (gr["lags"] == p)]
                    cells.append(f"{int((s['p_bh'] < 0.05).sum())} of {len(s)}")
            L.append(f"| {inp} | " + " | ".join(cells) + " |")
    co = res.get("coint")
    if co is not None and len(co):
        eg = co[co["test"] == "Engle-Granger"]
        L += ["", "## Cointegration (weekly log levels)", "",
              "Engle-Granger: number of producers (of 10) with a cointegrating relation at 5%:", "",
              "| specification | cointegrated | median half-life (weeks) |", "|---|---|---|"]
        for spec, s in eg.groupby("spec", sort=False):
            hl = s.loc[s["cointegrated_5pct"], "half_life_weeks"].median()
            L.append(f"| {spec} | {int(s['cointegrated_5pct'].sum())} of {len(s)} | "
                     f"{'' if pd.isna(hl) else f'{hl:.0f}'} |")
        jo = co[co["test"] == "Johansen trace"]
        if len(jo):
            L += ["", "Johansen trace test (price, market, four inputs): cointegrating vectors at 5%: " +
                  ", ".join(f"{r['ticker']} {int(r['n_vectors_5pct'])}" for _, r in jo.iterrows())]
    vi = res.get("var")
    if vi is not None and len(vi):
        L += ["", "## VAR impulse responses (region-average steel return; 1-s.d. input shock)", "",
              "Cumulative response after 8 weeks, in % (90% band). Order: input, market, steel.", "",
              "| region | " + " | ".join(vi["input"].unique()) + " |", "|---|" + "---|" * vi["input"].nunique()]
        last = vi[vi["h"] == IRF_HORIZON]
        for r in REGION_ORDER:
            cells = []
            for inp in vi["input"].unique():
                s = last[(last["region"] == r) & (last["input"] == inp)]
                cells.append("" if s.empty else f"{100*s['cum'].iloc[0]:+.2f} ({100*s['cum_lo'].iloc[0]:+.2f} to {100*s['cum_hi'].iloc[0]:+.2f})")
            L.append(f"| {r} | " + " | ".join(cells) + " |")
    if errors:
        L += ["", "## Failed analyses", "", "See errors.txt: " + "; ".join(e.split(":")[0] for e in errors)]
    (OUT / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def charts(res, region):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    rb = res.get("rolling")
    if rb is not None and len(rb):
        r = rb.assign(region=rb["ticker"].map(region)).groupby(["region", "var", "date"])["beta"].mean().reset_index()
        fig, axes = plt.subplots(len(CORE), 1, figsize=(9, 2.4 * len(CORE)), sharex=True)
        for ax, k in zip(axes, CORE):
            for reg in REGION_ORDER:
                s = r[(r["var"] == k) & (r["region"] == reg)]
                ax.plot(pd.to_datetime(s["date"]), s["beta"], label=reg, lw=1.2)
            ax.axhline(0, color="grey", lw=0.6)
            ax.set_ylabel(LABEL[k])
        axes[0].legend(ncol=4, fontsize=8)
        axes[0].set_title(f"{ROLL_WEEKS}-week rolling betas (core model, region average)")
        fig.tight_layout()
        fig.savefig(OUT / "rolling_betas.png", dpi=130)
        plt.close(fig)
    vi = res.get("var")
    if vi is not None and len(vi):
        inputs = list(vi["input"].unique())
        fig, axes = plt.subplots(len(REGION_ORDER), len(inputs), figsize=(2.6 * len(inputs), 2.1 * len(REGION_ORDER)),
                                 sharex=True, sharey=True)
        for i, reg in enumerate(REGION_ORDER):
            for j, inp in enumerate(inputs):
                ax = axes[i, j]
                s = vi[(vi["region"] == reg) & (vi["input"] == inp)]
                ax.fill_between(s["h"], 100 * s["cum_lo"], 100 * s["cum_hi"], alpha=0.25)
                ax.plot(s["h"], 100 * s["cum"], lw=1.4)
                ax.axhline(0, color="grey", lw=0.6)
                if i == 0:
                    ax.set_title(inp, fontsize=9)
                if j == 0:
                    ax.set_ylabel(reg)
        fig.suptitle("Cumulative response of steel returns (%) to a 1-s.d. input shock, weeks", fontsize=10)
        fig.tight_layout()
        fig.savefig(OUT / "var_irf.png", dpi=130)
        plt.close(fig)


def main():
    for f in ("panel_daily.csv", "panel_weekly.csv"):
        if not (PROCESSED / f).exists():
            print(f"{f} not found: run scripts/features/build_panel.py first", file=sys.stderr)
            return 1
    OUT.mkdir(parents=True, exist_ok=True)
    cfg, region, market_series, daily, weekly = load()

    res = {}
    fw = step("factor regressions (weekly)", factor_regressions, weekly, "weekly")
    fd = step("factor regressions (daily)", factor_regressions, daily, "daily")
    parts = [x for x in (fw, fd) if x is not None]
    res["factor"] = pd.concat(parts, ignore_index=True) if parts else None
    pr = step("pooled panel by region", panel_regions, weekly, region)
    if pr is not None:
        res["panel_betas"], res["panel_equality"] = pr
    res["rolling"] = step("rolling betas", rolling_betas, weekly)
    res["granger"] = step("Granger causality", granger, weekly)
    lv = step("weekly levels", weekly_levels, daily, market_series)
    res["coint"] = step("cointegration", cointegration, lv) if lv is not None else None
    res["var"] = step("VAR impulse responses", var_irf, weekly, region)

    files = {"factor": "factor_betas.csv", "panel_betas": "panel_betas.csv", "panel_equality": "panel_equality.csv",
             "rolling": "rolling_betas.csv", "granger": "granger.csv", "coint": "cointegration.csv",
             "var": "var_irf.csv"}
    for key, name in files.items():
        if res.get(key) is not None:
            res[key].to_csv(OUT / name, index=False, float_format="%.6g", date_format="%Y-%m-%d")
    step("summary", write_summary, res)
    step("charts", charts, res, region)
    (OUT / "errors.txt").write_text("\n\n".join(errors) if errors else "none\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}/ ({len(errors)} failed analyses; see errors.txt)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
