#!/usr/bin/env python3
"""
Stage 1: descriptive correlation between steel producers' returns and their
inputs (HRC, iron ore, scrap, gas, power, oil, coking coal, freight), by producer and region.

Monthly part (corr_monthly.csv): producer returns summed by calendar month, against the
month-on-month log change of monthly price series (US scrap PPI, US steel PPI, World Bank
iron ore), matched by the month the price refers to. Publication lag does not matter for
this description; it does for prediction (configs/panel.yaml).

Coking coal, scrap and freight use stand-ins: Dalian coking coal futures (CNY, China), the
share prices of Warrior Met Coal (HCC) and Sims Ltd (scrap recycler), and the BDRY
freight-futures ETF. HCC, Sims and BDRY are traded securities, so part of their correlation with steel shares is shared
stock-market mood rather than cost.

Reads the Stage 0 panels (run scripts/features/build_panel.py first) and writes
data/processed/stage1/ (git-ignored, rebuilt each run):

  corr_full.csv      full-sample correlation per producer and input, weekly and daily:
                       raw        Pearson correlation of returns
                       spearman   rank correlation (robust to outliers)
                       mkt_adj    partial correlation after removing the producer's
                                  regional market return from both series
                       mkt_fx_adj as mkt_adj, also removing the local currency (not
                                  for USD-quoted listings)
                     with n and a 95% interval (Fisher z; assumes independent weeks)
  corr_region.csv    the same averaged over the producers of each region
  corr_periods.csv   weekly raw and mkt_adj correlation by sub-period
  rolling.csv        52-week rolling raw and mkt_adj weekly correlation
  corr_monthly.csv   monthly correlation with monthly price series (scrap PPI and others), lags -2..2
  leadlag.csv        correlation of producer return in period t with input return in
                     period t-k (k > 0: the input moved first), raw and mkt_adj,
                     weekly k = -4..4 and daily k = -5..5, with the 95% band
  summary.md         the main tables in readable form
  *.png              charts, if matplotlib is installed

Alignment: input returns are the panel's "overlap" columns (<series>__ret), so k=0 is
the same time window as the producer's return. See README.md, "Return panel".

Usage (from the repo root):
  python3 scripts/analysis/stage1_correlations.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
PROCESSED = REPO / "data" / "processed"
OUT = PROCESSED / "stage1"

INPUTS = {                       # panel column stem -> short label
    "us_hrc_futures": "HRC",
    "iron_ore_futures": "Iron ore",
    "henry_hub_futures": "Henry Hub gas",
    "ttf_gas_futures": "TTF gas",
    "eu_power_de_da": "DE power",
    "brent_spot": "Brent oil",
    "coking_coal_dce": "Coking coal (DCE)",
    "met_coal_hcc": "Met-coal miner (HCC)",
    "freight_bdry": "Freight (BDRY)",
    "scrap_sims": "Scrap recycler (Sims)",
}
# Monthly series, compared month by month by observation month (see monthly()).
MONTHLY = {
    "us_scrap_ppi": "US scrap PPI",
    "us_steel_mill_ppi": "US steel PPI",
    "iron_ore_wb": "Iron ore (World Bank)",
}
MONTHLY_LAGS = range(-2, 3)
RAW_INPUTS = REPO / "data" / "raw" / "inputs" / "inputs_daily.csv"
REGIONS = {"US": ["NUE", "STLD", "CLF"], "EU": ["MT", "TKA.DE", "SZG.DE"],
           "JP": ["5401.T", "5411.T"], "KR": ["005490.KS", "004020.KS"]}
PERIODS = [("2015-2019", "2015-01-01", "2019-12-31"), ("2020", "2020-01-01", "2020-12-31"),
           ("2021-2022", "2021-01-01", "2022-12-31"), ("2023-2026", "2023-01-01", "2026-12-31")]
ROLL_WEEKS = 52
LAGS = {"weekly": range(-4, 5), "daily": range(-5, 6)}


# --------------------------------------------------------------------------- statistics

def fisher_ci(r, n, k=0):
    """95% interval for a correlation (k = number of variables partialled out)."""
    if n - k <= 3 or not np.isfinite(r) or abs(r) >= 1:
        return np.nan, np.nan
    z, se = np.arctanh(r), 1 / np.sqrt(n - k - 3)
    return np.tanh(z - 1.96 * se), np.tanh(z + 1.96 * se)


def residual(y, X):
    """Residual of y after OLS on X with a constant."""
    A = np.column_stack([np.ones(len(y)), X])
    beta, *_ = np.linalg.lstsq(A, y, rcond=None)
    return y - A @ beta


def partial_corr(df, y, x, controls):
    """Correlation of y and x after removing the controls from both. Returns (r, n, k)."""
    cols = [y, x] + controls
    d = df[cols].dropna()
    if len(d) < 30:
        return np.nan, len(d), len(controls)
    if not controls:
        return d[y].corr(d[x]), len(d), 0
    X = d[controls].to_numpy()
    ry, rx = residual(d[y].to_numpy(), X), residual(d[x].to_numpy(), X)
    return float(np.corrcoef(ry, rx)[0, 1]), len(d), len(controls)


def rolling_partial(y, x, m, window):
    """Rolling correlation of y and x, raw and after removing m (first-order partial)."""
    d = pd.DataFrame({"y": y, "x": x, "m": m})
    minp = int(window * 0.8)
    r_yx = d["y"].rolling(window, min_periods=minp).corr(d["x"])
    r_ym = d["y"].rolling(window, min_periods=minp).corr(d["m"])
    r_xm = d["x"].rolling(window, min_periods=minp).corr(d["m"])
    part = (r_yx - r_ym * r_xm) / np.sqrt((1 - r_ym ** 2) * (1 - r_xm ** 2))
    return r_yx, part


# --------------------------------------------------------------------------- analyses

def controls_for(g, with_fx):
    c = ["mkt__ret"]
    if with_fx and g["fx_local__ret"].notna().any():
        c.append("fx_local__ret")
    return c


def full_sample(panel, freq):
    rows = []
    for t, g in panel.groupby("ticker", sort=False):
        for stem, label in INPUTS.items():
            x = f"{stem}__ret"
            if x not in g:
                continue
            d = g[["ret", x]].dropna()
            out = {"freq": freq, "ticker": t, "input": label}
            r, n = d["ret"].corr(d[x]), len(d)
            out.update(raw=r, n=n)
            out["raw_lo"], out["raw_hi"] = fisher_ci(r, n)
            out["spearman"] = d["ret"].rank().corr(d[x].rank())
            for name, fx in (("mkt_adj", False), ("mkt_fx_adj", True)):
                ctl = controls_for(g, fx)
                if name == "mkt_fx_adj" and "fx_local__ret" not in ctl:
                    out[name] = out[f"{name}_lo"] = out[f"{name}_hi"] = np.nan
                    continue
                r2, n2, k = partial_corr(g, "ret", x, ctl)
                out[name] = r2
                out[f"{name}_lo"], out[f"{name}_hi"] = fisher_ci(r2, n2, k)
            rows.append(out)
    return pd.DataFrame(rows)


def by_region(full):
    region_of = {t: r for r, ts in REGIONS.items() for t in ts}
    f = full.assign(region=full["ticker"].map(region_of))
    cols = ["raw", "spearman", "mkt_adj", "mkt_fx_adj"]
    return f.groupby(["freq", "region", "input"], sort=False)[cols].mean().reset_index()


def periods(weekly):
    rows = []
    for name, a, b in PERIODS:
        w = weekly[(weekly["date"] >= a) & (weekly["date"] <= b)]
        for t, g in w.groupby("ticker", sort=False):
            for stem, label in INPUTS.items():
                x = f"{stem}__ret"
                r, n, _ = partial_corr(g, "ret", x, [])
                p, _, _ = partial_corr(g, "ret", x, ["mkt__ret"])
                rows.append({"period": name, "ticker": t, "input": label, "n": n, "raw": r, "mkt_adj": p})
    return pd.DataFrame(rows)


def rolling(weekly):
    out = []
    for t, g in weekly.groupby("ticker", sort=False):
        g = g.sort_values("date")
        for stem, label in INPUTS.items():
            raw, part = rolling_partial(g["ret"], g[f"{stem}__ret"], g["mkt__ret"], ROLL_WEEKS)
            out.append(pd.DataFrame({"date": g["date"], "ticker": t, "input": label,
                                     "raw": raw, "mkt_adj": part}))
    r = pd.concat(out, ignore_index=True)
    return r.dropna(subset=["raw"])


def lead_lag(panel, freq):
    rows = []
    for t, g in panel.groupby("ticker", sort=False):
        g = g.sort_values("date").reset_index(drop=True)
        m = g["mkt__ret"]
        y = g["ret"]
        ok_y = y.notna() & m.notna()
        y_adj = pd.Series(np.nan, index=g.index)
        y_adj[ok_y] = residual(y[ok_y].to_numpy(), m[ok_y].to_numpy()[:, None])
        for stem, label in INPUTS.items():
            x = g[f"{stem}__ret"]
            ok_x = x.notna() & m.notna()
            if ok_x.sum() < 60:
                continue
            x_adj = pd.Series(np.nan, index=g.index)
            x_adj[ok_x] = residual(x[ok_x].to_numpy(), m[ok_x].to_numpy()[:, None])
            for k in LAGS[freq]:
                xs, xas = x.shift(k), x_adj.shift(k)          # k > 0: input from k periods earlier
                d = pd.DataFrame({"y": y, "x": xs, "ya": y_adj, "xa": xas}).dropna()
                n = len(d)
                rows.append({"freq": freq, "ticker": t, "input": label, "k": k, "n": n,
                             "raw": d["y"].corr(d["x"]), "mkt_adj": d["ya"].corr(d["xa"]),
                             "band": 1.96 / np.sqrt(n) if n else np.nan})
    return pd.DataFrame(rows)


def monthly(daily):
    """
    Monthly correlation of producer returns with monthly price series, raw and after
    removing the producer's market return, at lags k (k > 0: the price changed k months
    before the share return). The last, unfinished month is dropped.
    """
    if not RAW_INPUTS.exists():
        return pd.DataFrame()
    raw = pd.read_csv(RAW_INPUTS)
    raw = raw.sort_values("retrieved_at").drop_duplicates(["date", "series"], keep="last")
    raw = raw[raw["series"].isin(MONTHLY)]
    raw["month"] = pd.to_datetime(raw["date"]).dt.to_period("M")
    raw["value"] = pd.to_numeric(raw["value"], errors="coerce")
    series = {s: g.set_index("month")["value"].sort_index() for s, g in raw.groupby("series")}
    d = daily.copy()
    d["month"] = d["date"].dt.to_period("M")
    last = d["month"].max()
    rows = []
    for t, g in d[d["month"] < last].groupby("ticker", sort=False):
        m = g.groupby("month").agg(ret=("ret", "sum"), mkt=("mkt__ret", "sum"), n=("ret", "count"))
        m = m[m["n"] >= 10]
        for s, label in MONTHLY.items():
            if s not in series:
                continue
            chg = np.log(series[s]).diff()
            for k in MONTHLY_LAGS:
                x = chg.copy()
                x.index = x.index + k          # price of month m-k paired with return of month m
                j = m.join(x.rename("x"), how="inner").dropna()
                if len(j) < 24:
                    continue
                r = j["ret"].corr(j["x"])
                ry, rx = residual(j["ret"].to_numpy(), j[["mkt"]].to_numpy()), residual(j["x"].to_numpy(), j[["mkt"]].to_numpy())
                p = float(np.corrcoef(ry, rx)[0, 1])
                lo, hi = fisher_ci(p, len(j), 1)
                rows.append({"ticker": t, "input": label, "k": k, "n": len(j), "raw": r,
                             "mkt_adj": p, "mkt_adj_lo": lo, "mkt_adj_hi": hi})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- outputs

def table(df, index, columns, values, fmt="{:+.2f}"):
    p = df.pivot_table(index=index, columns=columns, values=values, sort=False)
    head = "| " + " | ".join([index] + [str(c) for c in p.columns]) + " |"
    sep = "|" + "---|" * (len(p.columns) + 1)
    body = ["| " + " | ".join([str(i)] + ["" if pd.isna(v) else fmt.format(v) for v in row]) + " |"
            for i, row in zip(p.index, p.to_numpy())]
    return [head, sep] + body


def write_summary(full, region, per, ll, weekly, mon=None):
    wk = full[full["freq"] == "weekly"]
    L = ["# Stage 1: correlation of steel producers with their inputs", "",
         "Generated by `scripts/analysis/stage1_correlations.py` from the Stage 0 panels.", "",
         f"Weekly sample: {weekly['date'].min().date()} to {weekly['date'].max().date()}, "
         "weeks ending Wednesday. Returns are log returns; power is the change in EUR/MWh. "
         "TTF starts 2017-10 and DE power 2018-10. `mkt_adj` removes the producer's regional market "
         "index from both series; it shows the link beyond the general market move.", "",
         "## Weekly, by region (average over the region's producers)", "", "### Raw correlation", ""]
    rw = region[region["freq"] == "weekly"]
    L += table(rw, "region", "input", "raw")
    L += ["", "### Market-adjusted", ""]
    L += table(rw, "region", "input", "mkt_adj")
    L += ["", "### Market- and FX-adjusted (non-USD listings only)", ""]
    L += table(rw[rw["region"] != "US"], "region", "input", "mkt_fx_adj")
    L += ["", "## Weekly, by producer: market-adjusted (95% interval in corr_full.csv)", ""]
    L += table(wk, "ticker", "input", "mkt_adj")
    L += ["", "## Weekly raw vs rank correlation (a large gap means outliers drive the result)", ""]
    cmp = wk.assign(gap=wk["raw"] - wk["spearman"])
    L += table(cmp, "ticker", "input", "gap")
    L += ["", "## Daily, by region: market-adjusted", ""]
    L += table(region[region["freq"] == "daily"], "region", "input", "mkt_adj")
    L += ["", "## Sub-periods, weekly market-adjusted, averaged by region", ""]
    region_of = {t: r for r, ts in REGIONS.items() for t in ts}
    pr = per.assign(region=per["ticker"].map(region_of)).groupby(["region", "input", "period"],
                                                                 sort=False)["mkt_adj"].mean().reset_index()
    for inp in INPUTS.values():
        L += ["", f"### {inp}", ""]
        L += table(pr[pr["input"] == inp], "region", "period", "mkt_adj")
    L += ["", "## Lead-lag, weekly, market-adjusted, averaged by region", "",
          "k > 0: the input moved k weeks before the producer. Single-producer band is about "
          f"±{ll[(ll.freq == 'weekly')]['band'].median():.2f}; a region average of 2-3 producers "
          "is not much tighter, because the producers move together.", ""]
    llr = ll[ll["freq"] == "weekly"].assign(region=lambda d: d["ticker"].map(region_of))
    llr = llr.groupby(["region", "input", "k"], sort=False)["mkt_adj"].mean().reset_index()
    for inp in INPUTS.values():
        L += ["", f"### {inp}", ""]
        L += table(llr[llr["input"] == inp], "region", "k", "mkt_adj")
    if mon is not None and len(mon):
        L += ["", "## Monthly price series (k = 0: same month), market-adjusted, by producer", "",
              "Producer returns summed by calendar month against the month-on-month change of each "
              "monthly price, matched by the month the price refers to. About 140 months, so a "
              "single-producer value needs to exceed roughly ±0.17 to differ from zero.", ""]
        L += table(mon[mon["k"] == 0], "ticker", "input", "mkt_adj")
        mr = mon.assign(region=mon["ticker"].map(region_of)).groupby(["region", "input", "k"], sort=False)["mkt_adj"].mean().reset_index()
        for inp in MONTHLY.values():
            L += ["", f"### {inp}, by lag (k > 0: the price changed k months earlier), region average", ""]
            L += table(mr[mr["input"] == inp], "region", "k", "mkt_adj")
    (OUT / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def charts(full, rollingdf, ll):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed: charts skipped (pip install matplotlib)")
        return
    order = [t for ts in REGIONS.values() for t in ts]
    inputs = list(INPUTS.values())

    for measure in ("raw", "mkt_adj"):
        wk = full[full["freq"] == "weekly"].pivot(index="ticker", columns="input", values=measure)
        wk = wk.reindex(index=order, columns=inputs)
        fig, ax = plt.subplots(figsize=(7, 5.5))
        im = ax.imshow(wk.to_numpy(), cmap="RdBu_r", vmin=-0.4, vmax=0.4)
        ax.set_xticks(range(len(inputs)), inputs, rotation=30, ha="right")
        ax.set_yticks(range(len(order)), order)
        for i in range(len(order)):
            for j in range(len(inputs)):
                v = wk.iat[i, j]
                if np.isfinite(v):
                    ax.text(j, i, f"{v:+.2f}", ha="center", va="center", fontsize=8)
        title = "raw" if measure == "raw" else "market-adjusted"
        ax.set_title(f"Weekly correlation, producer vs input ({title})")
        fig.colorbar(im, ax=ax, shrink=0.8)
        fig.tight_layout()
        fig.savefig(OUT / f"heatmap_weekly_{measure}.png", dpi=130)
        plt.close(fig)

    region_of = {t: r for r, ts in REGIONS.items() for t in ts}
    rr = rollingdf.assign(region=rollingdf["ticker"].map(region_of))
    rr = rr.groupby(["region", "input", "date"])["mkt_adj"].mean().reset_index()
    fig, axes = plt.subplots(len(inputs), 1, figsize=(9, 2.4 * len(inputs)), sharex=True)
    for ax, inp in zip(axes, inputs):
        for reg in REGIONS:
            s = rr[(rr["input"] == inp) & (rr["region"] == reg)]
            ax.plot(s["date"], s["mkt_adj"], label=reg, lw=1.2)
        ax.axhline(0, color="grey", lw=0.6)
        ax.set_ylabel(inp)
        ax.set_ylim(-0.6, 0.6)
    axes[0].legend(ncol=4, fontsize=8, loc="upper left")
    axes[0].set_title(f"{ROLL_WEEKS}-week rolling correlation, market-adjusted, region average")
    fig.tight_layout()
    fig.savefig(OUT / "rolling_weekly_mkt_adj.png", dpi=130)
    plt.close(fig)

    llw = ll[ll["freq"] == "weekly"].assign(region=lambda d: d["ticker"].map(region_of))
    llw = llw.groupby(["region", "input", "k"])[["mkt_adj", "band"]].mean().reset_index()
    fig, axes = plt.subplots(len(REGIONS), len(inputs), figsize=(2.3 * len(inputs), 2 * len(REGIONS)),
                             sharex=True, sharey=True)
    for i, reg in enumerate(REGIONS):
        for j, inp in enumerate(inputs):
            ax = axes[i, j]
            s = llw[(llw["region"] == reg) & (llw["input"] == inp)]
            ax.bar(s["k"], s["mkt_adj"], color=["#c44" if k == 0 else "#47a" for k in s["k"]])
            if len(s):
                b = s["band"].iloc[0]
                ax.axhspan(-b, b, color="grey", alpha=0.15)
            ax.axhline(0, color="grey", lw=0.6)
            if i == 0:
                ax.set_title(inp, fontsize=9)
            if j == 0:
                ax.set_ylabel(reg)
    fig.suptitle("Weekly lead-lag, market-adjusted (k > 0: input moved first; grey: ±1.96/√n)", fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "leadlag_weekly_mkt_adj.png", dpi=130)
    plt.close(fig)


def main():
    files = {f: PROCESSED / f"panel_{f}.csv" for f in ("daily", "weekly")}
    if not all(p.exists() for p in files.values()):
        print("panel files not found: run scripts/features/build_panel.py first", file=sys.stderr)
        return 1
    daily = pd.read_csv(files["daily"], parse_dates=["date"])
    weekly = pd.read_csv(files["weekly"], parse_dates=["date", "week_end"])
    missing = [stem for stem in INPUTS if f"{stem}__ret" not in weekly]
    for stem in missing:
        print(f"WARN  {stem}: not in the panel (fetch it and rebuild the panel); skipped")
        INPUTS.pop(stem)
    OUT.mkdir(parents=True, exist_ok=True)

    full = pd.concat([full_sample(weekly, "weekly"), full_sample(daily, "daily")], ignore_index=True)
    region = by_region(full)
    per = periods(weekly)
    roll = rolling(weekly)
    ll = pd.concat([lead_lag(weekly, "weekly"), lead_lag(daily, "daily")], ignore_index=True)
    mon = monthly(daily)

    full.to_csv(OUT / "corr_full.csv", index=False, float_format="%.4f")
    region.to_csv(OUT / "corr_region.csv", index=False, float_format="%.4f")
    per.to_csv(OUT / "corr_periods.csv", index=False, float_format="%.4f")
    roll.to_csv(OUT / "rolling.csv", index=False, float_format="%.4f", date_format="%Y-%m-%d")
    ll.to_csv(OUT / "leadlag.csv", index=False, float_format="%.4f")
    mon.to_csv(OUT / "corr_monthly.csv", index=False, float_format="%.4f")
    write_summary(full, region, per, ll, weekly, mon)
    charts(full, roll, ll)
    print(f"wrote {OUT.relative_to(REPO)}/: corr_full, corr_region, corr_periods, rolling, leadlag, corr_monthly, summary.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
