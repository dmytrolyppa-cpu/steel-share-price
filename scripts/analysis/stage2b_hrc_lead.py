#!/usr/bin/env python3
"""
Stage 2b follow-up: does a month of Chinese HRC futures (SHFE) lead steel share returns?

stage2b_steel_economics.py found that the 1-month return of Chinese HRC, known at month
end, goes with higher share returns the next month. This script tests how robust that is:

  hrc_lead_by_period.csv    the monthly result by sub-period, without 2020, with controls
                            for the share's and the market's own last month, and by region
  hrc_lead_by_producer.csv  the same regression for each producer on its own (Newey-West)
  hrc_lead_grid.csv         weekly windows instead of calendar months: Chinese HRC over the
                            last L weeks against the share return over the next H weeks
                            (L, H in 1, 2, 4, 8, 13), raw and in excess of beta x market
  hrc_lead_phases.csv       the 4-week/4-week case on non-overlapping windows, for each of
                            the four possible starting weeks
  hrc_lead_inputs.csv       the 4-week/4-week case for other inputs too (is it Chinese HRC
                            in particular, or any China or commodity move?)
  hrc_lead_timing.csv       where in the month it comes from: the first or second half of
                            month t's HRC move, and the first 5 trading days of month t+1
                            or the rest
  hrc_lead_strategy.csv     a timing rule with no fitted parameters: hold the producers next
                            month when Chinese HRC rose this month (long/flat), or long/short;
                            also market-hedged. Costs 0, 10 and 25 bps per side. By period.
  hrc_lead_strategy_monthly.csv  monthly returns of each rule, for charts
  hrc_lead.md               summary
  hrc_lead.png              cumulative returns of the rules (with matplotlib)

Usage (from the repo root, after build_panel.py):
  python3 scripts/analysis/stage2b_hrc_lead.py
"""
import sys
import traceback
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage2b_steel_economics as s2b  # noqa: E402  (reuses the panel and regression code)

REPO = Path(__file__).resolve().parents[2]
PROCESSED = REPO / "data" / "processed"
OUT = PROCESSED / "stage2b"
SIGNAL = "cn_hrc_shfe"
WINDOWS = (1, 2, 4, 8, 13)
WEEK_BETA, WEEK_BETA_MIN = 104, 52
PERIODS = [("2015-01", "2019-12"), ("2020-01", "2022-12"), ("2023-01", "2026-12")]
COSTS_BPS = (0, 10, 25)
OTHER_INPUTS = {"China HRC (SHFE)": "cn_hrc_shfe", "China rebar (SHFE)": "cn_rebar_shfe",
                "Iron ore (DCE)": "iron_ore_dce", "Coke (DCE)": "coke_dce",
                "Coking coal (DCE)": "coking_coal_dce", "HRC (CME)": "us_hrc_futures",
                "Iron ore (CME)": "iron_ore_futures", "Brent oil": "brent_spot",
                "Own market index": "mkt", "Own share return": "own"}

errors = []
step = s2b.step
s2b.errors = errors


def fe(df, y, x, h, time="month"):
    d = df.rename(columns={time: "month"}) if time != "month" else df
    return s2b.fe_fit(d, y, x, h)


def fe_multi(df, y, xs, L):
    """Pooled OLS with producer fixed effects and several regressors (z-scored), Driscoll-Kraay."""
    d = df[["ticker", "month", y] + xs].dropna()
    X = (d[xs] - d[xs].mean()) / d[xs].std()
    W = pd.concat([d[["ticker"]], X, d[[y]]], axis=1)
    cols = xs + [y]
    W[cols] = W[cols] - W.groupby("ticker")[cols].transform("mean")
    Xm, yy = W[xs].to_numpy(), W[y].to_numpy()
    XtXi = np.linalg.inv(Xm.T @ Xm)
    b = XtXi @ Xm.T @ yy
    e = yy - Xm @ b
    sc = pd.DataFrame(Xm * e[:, None]).groupby(d["month"].to_numpy()).sum().sort_index().to_numpy()
    T = len(sc)
    V = XtXi @ s2b.bartlett_long_run(sc, max(L, s2b.nw_lags(T))) @ XtXi * T / (T - 1)
    se = np.sqrt(np.diag(V))
    return [{"var": v, "coef_pct": 100 * bb, "t": bb / ss, "p": 2 * stats.t.sf(abs(bb / ss), T - 1),
             "months": T} for v, bb, ss in zip(xs, b, se)]


def row(tag, r):
    return {"case": tag, "coef_pct": 100 * r["coef"], "t": r["t"], "p": r["p"], "months": r["months"],
            "n": r["n"], "first": r["first"], "last": r["last"]} if r else {"case": tag}


# --------------------------------------------------------------------------- monthly

def by_period(mp):
    x, rows = "cn_hrc_ret1", []
    for tgt in ("raw", "excess"):
        y = f"y_{tgt}_h1"
        rows.append({"target": tgt, **row("All months", fe(mp, y, x, 1))})
        for a, b in PERIODS:
            rows.append({"target": tgt, **row(f"{a} to {b}", fe(mp[(mp.month >= a) & (mp.month <= b)], y, x, 1))})
        rows.append({"target": tgt, **row("Without 2020", fe(mp[~mp.month.str.startswith("2020")], y, x, 1))})
        for r_ in s2b.REGION_ORDER:
            rows.append({"target": tgt, **row(f"Region {r_}", fe(mp[mp.region == r_], y, x, 1))})
    mpc = mp.copy()
    for tgt in ("raw", "excess"):
        res = fe_multi(mpc, f"y_{tgt}_h1", [x, "ret", "mkt"], 1)
        for r in res:
            rows.append({"target": tgt, "case": f"With controls: {r['var']}",
                         **{k: r[k] for k in ("coef_pct", "t", "p", "months")}})
    mpc["y_mkt_h1"] = mpc.groupby("ticker")["mkt"].shift(-1)
    rows.append({"target": "market", **row("Next month's regional market return", fe(mpc, "y_mkt_h1", x, 1))})
    return pd.DataFrame(rows)


def by_producer(mp):
    x, rows = "cn_hrc_ret1", []
    sd = mp[x].std()
    for t, g in mp.groupby("ticker", sort=False):
        for tgt in ("raw", "excess"):
            d = g[[x, f"y_{tgt}_h1"]].dropna()
            if len(d) < 36:
                continue
            Xc = np.column_stack([np.ones(len(d)), d[x].to_numpy() / sd])
            b, se, _, r2 = s2b.ols_hac(d[f"y_{tgt}_h1"].to_numpy(), Xc, s2b.nw_lags(len(d)))
            rows.append({"ticker": t, "region": g["region"].iloc[0], "target": tgt, "coef_pct": 100 * b[1],
                         "t": b[1] / se[1], "p": 2 * stats.norm.sf(abs(b[1] / se[1])), "r2": r2, "months": len(d)})
    return pd.DataFrame(rows)


def timing(daily, mp):
    d = daily.sort_values(["ticker", "date"]).copy()
    d["month"] = d["date"].dt.to_period("M").astype(str)
    d["half"] = np.where(d["date"].dt.day <= 15, "h1", "h2")
    d["tday"] = d.groupby(["ticker", "month"]).cumcount()
    c = f"{SIGNAL}__ret_known"
    sig = d.pivot_table(index=["ticker", "month"], columns="half", values=c, aggfunc="sum").rename(
        columns={"h1": "hrc_first_half", "h2": "hrc_second_half"})
    first5 = d[d["tday"] < 5].groupby(["ticker", "month"])["ret"].sum(min_count=1).rename("ret_first5")
    rest = d[d["tday"] >= 5].groupby(["ticker", "month"])["ret"].sum(min_count=1).rename("ret_rest")
    m = mp.set_index(["ticker", "month"]).join(sig).join(first5).join(rest).reset_index()
    m = m.sort_values(["ticker", "month"])
    g = m.groupby("ticker")
    m["y_next_first5"] = g["ret_first5"].shift(-1)
    m["y_next_rest"] = g["ret_rest"].shift(-1)
    rows = []
    for r in fe_multi(m, "y_raw_h1", ["hrc_first_half", "hrc_second_half"], 1):
        rows.append({"question": "Which half of month t's HRC move", "target": "next month, raw", **r})
    for y, lab in (("y_next_first5", "first 5 trading days of next month"), ("y_next_rest", "rest of next month")):
        r = fe(m, y, "cn_hrc_ret1", 1)
        rows.append({"question": "When in month t+1 the shares move", "target": lab, "var": "cn_hrc_ret1",
                     **({"coef_pct": 100 * r["coef"], "t": r["t"], "p": r["p"], "months": r["months"]} if r else {})})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- weekly

def weekly_frame(weekly):
    w = weekly.sort_values(["ticker", "week_end"]).copy()
    w["week"] = w["week_end"].dt.strftime("%Y-%m-%d")
    g = w.groupby("ticker", group_keys=False)
    cov = g.apply(lambda x: x["ret"].rolling(WEEK_BETA, min_periods=WEEK_BETA_MIN).cov(x["mkt__ret"]))
    var = g.apply(lambda x: x["mkt__ret"].rolling(WEEK_BETA, min_periods=WEEK_BETA_MIN).var())
    w["beta_w"] = cov / var
    for H in WINDOWS:
        fr = sum(g["ret"].shift(-k) for k in range(1, H + 1))
        fm = sum(g["mkt__ret"].shift(-k) for k in range(1, H + 1))
        w[f"y_raw_w{H}"] = fr
        w[f"y_excess_w{H}"] = fr - w["beta_w"] * fm
    return w


def past(w, col, L):
    return w.groupby("ticker")[col].transform(lambda x: x.rolling(L, min_periods=L).sum())


def grid(w):
    rows = []
    for L in WINDOWS:
        w[f"sig_l{L}"] = past(w, f"{SIGNAL}__ret_known", L)
        for H in WINDOWS:
            for tgt in ("raw", "excess"):
                r = fe(w, f"y_{tgt}_w{H}", f"sig_l{L}", H, time="week")
                if r:
                    rows.append({"lookback_weeks": L, "horizon_weeks": H, "target": tgt, "coef_pct": 100 * r["coef"],
                                 "t": r["t"], "p": r["p"], "weeks": r["months"]})
    return pd.DataFrame(rows)


def phases(w):
    rows = []
    w = w.copy()
    w["sig_l4"] = past(w, f"{SIGNAL}__ret_known", 4)
    w["wi"] = w.groupby("ticker").cumcount()
    for ph in range(4):
        sub = w[w["wi"] % 4 == ph]
        for tgt in ("raw", "excess"):
            r = fe(sub, f"y_{tgt}_w4", "sig_l4", 1, time="week")
            if r:
                rows.append({"start_week": ph, "target": tgt, "coef_pct": 100 * r["coef"], "t": r["t"], "p": r["p"],
                             "windows": r["months"]})
    return pd.DataFrame(rows)


def inputs_compare(w):
    rows = []
    w = w.copy()
    for lab, s in OTHER_INPUTS.items():
        col = "mkt__ret_known" if s == "mkt" else "ret" if s == "own" else f"{s}__ret_known"
        if col not in w:
            continue
        w["x"] = past(w, col, 4)
        for tgt in ("raw", "excess"):
            r = fe(w, f"y_{tgt}_w4", "x", 4, time="week")
            if r:
                rows.append({"input": lab, "target": tgt, "coef_pct": 100 * r["coef"], "t": r["t"], "p": r["p"],
                             "weeks": r["months"]})
    df = pd.DataFrame(rows)
    df["p_bh"] = np.nan
    for _, idx in df.groupby("target").groups.items():
        df.loc[idx, "p_bh"] = s2b.bh(df.loc[idx, "p"])
    return df


# --------------------------------------------------------------------------- strategy

def drawdown(r):
    wealth = (1 + r).cumprod()
    return float((wealth / wealth.cummax() - 1).min())


def strategy(mp):
    m = mp.sort_values(["ticker", "month"]).copy()
    g = m.groupby("ticker")
    m["next_raw"] = np.expm1(g["ret"].shift(-1))
    m["next_hedged"] = np.expm1(m["y_excess_h1"])
    m["sig"] = np.sign(m["cn_hrc_ret1"])
    m = m.dropna(subset=["sig", "next_raw"])
    rules = {
        "Buy and hold": ("next_raw", lambda s: pd.Series(1.0, index=s.index)),
        "Long when HRC rose, else flat": ("next_raw", lambda s: (s > 0).astype(float)),
        "Long/short on HRC sign": ("next_raw", lambda s: s),
        "Market-hedged long/short on HRC sign": ("next_hedged", lambda s: s),
    }
    monthly, rows = [], []
    for name, (col, pos_fn) in rules.items():
        mm = m.dropna(subset=[col]).copy()
        mm["pos"] = pos_fn(mm["sig"])
        mm["turn"] = mm.groupby("ticker")["pos"].diff().abs().fillna(mm["pos"].abs())
        for c in COSTS_BPS:
            if name == "Buy and hold" and c:
                continue
            mm["r"] = mm["pos"] * mm[col] - mm["turn"] * c / 1e4
            ew = mm.groupby("month").agg(r=("r", "mean"), invested=("pos", lambda p: p.abs().mean()),
                                         turn=("turn", "mean"))
            ew.index = pd.PeriodIndex(ew.index, freq="M") + 1          # returns are earned in month t+1
            ew = ew.sort_index()
            monthly.append(ew.assign(rule=name, cost_bps=c).reset_index().rename(columns={"index": "month"}))
            for lab, a, b in [("All", None, None)] + [(f"{a} to {b}", a, b) for a, b in PERIODS]:
                e = ew
                if a:
                    e = ew[(ew.index >= pd.Period(a, "M")) & (ew.index <= pd.Period(b, "M"))]
                if len(e) < 12:
                    continue
                r = e["r"]
                rows.append({"rule": name, "cost_bps": c, "period": lab, "months": len(r),
                             "ann_return": 12 * r.mean(), "ann_vol": np.sqrt(12) * r.std(),
                             "sharpe": np.sqrt(12) * r.mean() / r.std() if r.std() > 0 else np.nan,
                             "max_drawdown": drawdown(r), "hit_rate": float((r > 0).mean()),
                             "share_invested": float(e["invested"].mean()),
                             "position_changes_per_year": 12 * float(e["turn"].mean())})
    mon = pd.concat(monthly, ignore_index=True)
    mon["month"] = mon["month"].astype(str)
    return pd.DataFrame(rows), mon


# --------------------------------------------------------------------------- outputs

def fmt(v, f="{:+.2f}"):
    return "" if v is None or (isinstance(v, float) and np.isnan(v)) else f.format(v)


def summary(res):
    L = ["# Stage 2b follow-up: does Chinese HRC lead steel shares by a month?", "",
         "Generated by `scripts/analysis/stage2b_hrc_lead.py`. Coefficients: change in the share's log return, "
         "in %, for a one-standard-deviation higher Chinese HRC return. Producer fixed effects and Driscoll-Kraay "
         "errors unless stated. Stars: * 10%, ** 5%, *** 1%.", ""]
    bp = res.get("by_period")
    if bp is not None:
        L += ["## Monthly: by period, controls and region", "", "| case | target | coef % | t | months |",
              "|---|---|---|---|---|"]
        for _, r in bp.iterrows():
            L.append(f"| {r['case']} | {r['target']} | {fmt(r.get('coef_pct'))}{s2b.stars(r.get('p'))} | "
                     f"{fmt(r.get('t'))} | {fmt(r.get('months'), '{:.0f}')} |")
        L.append("")
    pr = res.get("by_producer")
    if pr is not None:
        L += ["## Monthly, each producer on its own (Newey-West)", "", "| ticker | raw coef % | t | excess coef % | t |",
              "|---|---|---|---|---|"]
        for t, g in pr.groupby("ticker", sort=False):
            a, b = g[g.target == "raw"], g[g.target == "excess"]
            L.append(f"| {t} | {fmt(a.coef_pct.iloc[0]) if len(a) else ''}{s2b.stars(a.p.iloc[0]) if len(a) else ''} | "
                     f"{fmt(a.t.iloc[0]) if len(a) else ''} | {fmt(b.coef_pct.iloc[0]) if len(b) else ''}"
                     f"{s2b.stars(b.p.iloc[0]) if len(b) else ''} | {fmt(b.t.iloc[0]) if len(b) else ''} |")
        L.append("")
    gr = res.get("grid")
    if gr is not None and not gr.empty:
        for tgt in ("raw", "excess"):
            gg = gr[gr.target == tgt]
            L += [f"## Weekly windows, {tgt} target: t-statistic by lookback (rows) and horizon (columns)", "",
                  "| lookback \\ horizon | " + " | ".join(f"{h}w" for h in WINDOWS) + " |",
                  "|---|" + "---|" * len(WINDOWS)]
            for lb in WINDOWS:
                cells = []
                for h in WINDOWS:
                    c = gg[(gg.lookback_weeks == lb) & (gg.horizon_weeks == h)]
                    cells.append(f"{c.t.iloc[0]:+.1f}" if len(c) else "")
                L.append(f"| {lb}w | " + " | ".join(cells) + " |")
            L.append("")
    ph = res.get("phases")
    if ph is not None and not ph.empty:
        L += ["## 4 weeks on 4 weeks, non-overlapping windows, by starting week", "",
              "| start week | raw coef % | t | excess coef % | t |", "|---|---|---|---|---|"]
        for p_, g in ph.groupby("start_week"):
            a, b = g[g.target == "raw"].iloc[0], g[g.target == "excess"].iloc[0]
            L.append(f"| {p_} | {a.coef_pct:+.2f}{s2b.stars(a.p)} | {a.t:+.2f} | {b.coef_pct:+.2f}{s2b.stars(b.p)} | {b.t:+.2f} |")
        L.append("")
    ic = res.get("inputs")
    if ic is not None and not ic.empty:
        L += ["## Other inputs, 4 weeks on 4 weeks (Benjamini-Hochberg across inputs)", "",
              "| input | raw coef % | t | adj. p | excess coef % | t | adj. p |", "|---|---|---|---|---|---|---|"]
        for inp, g in ic.groupby("input", sort=False):
            a, b = g[g.target == "raw"].iloc[0], g[g.target == "excess"].iloc[0]
            L.append(f"| {inp} | {a.coef_pct:+.2f} | {a.t:+.2f} | {a.p_bh:.3f} | {b.coef_pct:+.2f} | {b.t:+.2f} | {b.p_bh:.3f} |")
        L.append("")
    tm = res.get("timing")
    if tm is not None and not tm.empty:
        L += ["## Where in the month", "", "| question | part | target | coef % | t |", "|---|---|---|---|---|"]
        for _, r in tm.iterrows():
            L.append(f"| {r['question']} | {r['var']} | {r['target']} | {fmt(r.get('coef_pct'))}{s2b.stars(r.get('p'))} | {fmt(r.get('t'))} |")
        L.append("")
    st = res.get("strategy")
    if st is not None and not st.empty:
        L += ["## Timing rule (equal weight across producers, local currency, rebalanced monthly)", "",
              "No fitted parameters: the position for month t+1 depends only on the sign of Chinese HRC's return in "
              "month t. Costs are charged per side on each change of position.", "",
              "| rule | cost bps | period | ann. return | ann. vol | Sharpe | max drawdown | changes/yr |",
              "|---|---|---|---|---|---|---|---|"]
        for _, r in st.iterrows():
            L.append(f"| {r['rule']} | {r['cost_bps']} | {r['period']} | {r['ann_return']:+.1%} | {r['ann_vol']:.1%} | "
                     f"{r['sharpe']:+.2f} | {r['max_drawdown']:.0%} | {r['position_changes_per_year']:.1f} |")
        L.append("")
    L += ["## Caveats", "",
          "- One signal, chosen after Stage 2b found it, so this is a robustness check of a known result, not a "
          "fresh test. The out-of-sample test in `monthly_oos.csv` (from 2020) is the cleanest evidence.",
          "- Weekly windows overlap; Driscoll-Kraay lags are at least the horizon.",
          "- Strategy returns are in local currency (as if the currency were hedged), before taxes, borrow costs "
          "for shorts and market impact. Korean and Japanese costs can exceed 25 bps.", ""]
    if errors:
        L += ["## Errors", "", "Some steps failed; see `hrc_lead_errors.txt`.", ""]
    (OUT / "hrc_lead.md").write_text("\n".join(L), encoding="utf-8")


def chart(mon):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 4.5))
    for (rule, c), g in mon.groupby(["rule", "cost_bps"], sort=False):
        if c not in (0, 10):
            continue
        if c == 0 and rule != "Buy and hold":
            continue
        x = pd.PeriodIndex(g["month"], freq="M").to_timestamp()
        ax.plot(x, (1 + g["r"]).cumprod(), lw=1.3, label=f"{rule}" + ("" if rule == "Buy and hold" else f", {c} bps"))
    ax.set_yscale("log")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    ax.set_title("Growth of 1, equal-weight steel producers, local currency")
    fig.tight_layout()
    fig.savefig(OUT / "hrc_lead.png", dpi=120)
    plt.close(fig)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cfg, region, daily, weekly = s2b.load()
    if f"{SIGNAL}__ret_known" not in daily:
        print(f"{SIGNAL} is not in the panel: fetch it and run build_panel.py first", file=sys.stderr)
        return 1
    mp = step("monthly panel", s2b.monthly_panel, daily, region)
    res = {}
    if mp is not None:
        res["by_period"] = step("monthly by period", by_period, mp)
        res["by_producer"] = step("monthly by producer", by_producer, mp)
        res["timing"] = step("where in the month", timing, daily, mp)
        out = step("timing rule", strategy, mp)
        if out is not None:
            res["strategy"], mon = out
            mon.to_csv(OUT / "hrc_lead_strategy_monthly.csv", index=False, float_format="%.6g")
            step("chart", chart, mon)
    w = step("weekly frame", weekly_frame, weekly)
    if w is not None:
        res["grid"] = step("weekly grid", grid, w)
        res["phases"] = step("non-overlapping phases", phases, w)
        res["inputs"] = step("other inputs", inputs_compare, w)
    for name, df in res.items():
        if df is not None:
            df.to_csv(OUT / f"hrc_lead_{name}.csv", index=False, float_format="%.6g")
    summary(res)
    (OUT / "hrc_lead_errors.txt").write_text("\n".join(errors) if errors else "none\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}/hrc_lead* ({len(errors)} failed step(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
