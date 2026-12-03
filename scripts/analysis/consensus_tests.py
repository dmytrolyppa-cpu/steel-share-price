#!/usr/bin/env python3
"""
Roadmap step 3, second part: the same question as margins_earnings.py, measured against
analyst consensus instead of the spread model. US producers (NUE, STLD, CLF), quarterly.

Consensus: Alpha Vantage EARNINGS_ESTIMATES (data/raw/consensus/consensus_alphavantage.csv).
Its answer holds past quarters back to 2017; these look like the last consensus before each
release (reported revenue differs from them by a few percent, almost never zero), but when
Alpha Vantage fixed them is not known. For a quarter with a daily snapshot saved before its
release, that snapshot is used instead (point in time); `consensus_source` says which.

Surprises (per quarter t):
  rev_surprise   log(reported revenue / consensus revenue) x 100, first-reported revenue
  eps_surprise   (reported diluted EPS - consensus EPS) / share price before the release x 100;
                 only quarters with a three-month EPS in XBRL (usually not the fourth quarter).
                 Reported EPS is GAAP; consensus is usually adjusted, so one-off items add noise.

Tests (pooled, errors clustered by calendar quarter, Benjamini-Hochberg across the family):
  A1 (primary for "do analysts lag spreads?"): rev_surprise on the quarter-on-quarter change in
     average CME HRC, input window shifted one month (log x 100), known at the period end
  A2: the same with the unshifted window
  A3: eps_surprise on the spread model's implied EBITDA change at the period end (H1 signal of
     margins_earnings.py, % of market cap)
  B1 (primary for "drift after results"): the H2 return window (day +2 to two days before the
     next release, at most 63 trading days, excess of beta x S&P 500) on rev_surprise
  B2: the same on eps_surprise
Data rule: an estimate whose analyst count is 0 is treated as missing (Alpha Vantage writes
0.00 there, for example STLD EPS for Q2 2022). Each test also reports a t-statistic with x
clipped at its 2.5th and 97.5th percentiles, to show results driven by a few quarters.
Checks (descriptive, not in the family): the release reaction (days -1 to +1) on each surprise.
If the consensus is genuine, surprises should move the price on the release days.

CLF in A1-A3 only from Q1 2021 (after its steel acquisitions); in B1-B2 for all quarters,
since a surprise against consensus does not depend on the business mix.

Reads data/processed/margins/ (run margins_earnings.py first) and the fundamentals panel.
Writes data/processed/margins/consensus_quarters.csv, consensus_tests.csv, consensus_summary.md.

Usage (from the repo root):
  python3 scripts/analysis/consensus_tests.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from margins_earnings import bh, cluster_ols, md_table  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
MARGINS = REPO / "data" / "processed" / "margins"
FUND = REPO / "data" / "processed" / "fundamentals"
AV_FILE = REPO / "data" / "raw" / "consensus" / "consensus_alphavantage.csv"
TICKERS = ["NUE", "STLD", "CLF"]
FIRST_QUARTER = {"NUE": "2017-01-01", "STLD": "2017-01-01", "CLF": "2017-01-01"}
SPREAD_FIRST = {"CLF": "2021-01-01"}        # tests A: CLF only after its 2020 acquisitions
MATCH_DAYS = 7                              # consensus end date vs fiscal period end (52/53-week quarters)


def consensus_by_quarter():
    raw = pd.read_csv(AV_FILE, dtype=str)
    raw = raw[(raw.module == "earningsEstimates") & (raw.period == "fiscal quarter") & raw.ticker.isin(TICKERS)].copy()
    raw["value"] = pd.to_numeric(raw.value, errors="coerce")
    raw["retrieved"] = pd.to_datetime(raw.retrieved_at.str[:10])
    raw["end"] = pd.to_datetime(raw.end_date)
    return raw


def pick(raw, ticker, end, event):
    """Latest snapshot retrieved before the release if one exists, else the first version seen."""
    g = raw[(raw.ticker == ticker) & ((raw.end - end).abs() <= pd.Timedelta(days=MATCH_DAYS))]
    if not len(g):
        return None, ""
    before = g[g.retrieved < event] if pd.notna(event) else g.iloc[0:0]
    if len(before):
        snap = before[before.retrieved == before.retrieved.max()]
        src = "snapshot before release"
    else:
        snap = g[g.retrieved == g.retrieved.min()]
        src = "Alpha Vantage history"
    snap = snap.sort_values("retrieved_at").drop_duplicates("field", keep="last")
    return dict(zip(snap.field, snap.value)), src


def build():
    periods = pd.read_csv(MARGINS / "periods.csv", parse_dates=["period_end", "event_date"])
    ev = pd.read_csv(MARGINS / "returns_events.csv", parse_dates=["period_end", "event_date"])
    longf = pd.read_csv(FUND / "fundamentals_long.csv", parse_dates=["end"])
    eps = longf[(longf.item == "eps_diluted") & (longf.months == 3)][["ticker", "end", "value_first"]]
    daily = pd.read_csv(FUND / "fundamentals_daily.csv", usecols=["date", "ticker", "close"], parse_dates=["date"])
    raw = consensus_by_quarter()
    rows = []
    for t in TICKERS:
        g = periods[periods.ticker == t].sort_values("period_end").reset_index(drop=True)
        px = daily[daily.ticker == t].set_index("date").close.sort_index().dropna()
        for i, r in g.iterrows():
            if r.period_end < pd.Timestamp(FIRST_QUARTER[t]) or pd.isna(r.revenue):
                continue
            cons, src = pick(raw, t, r.period_end, r.event_date)
            if not cons:
                continue
            # An estimate with zero analysts is a placeholder (Alpha Vantage writes 0.00): missing
            for est, cnt in (("eps_estimate_average", "eps_estimate_analyst_count"),
                             ("revenue_estimate_average", "revenue_estimate_analyst_count")):
                if not cons.get(cnt, 0) > 0:
                    cons[est] = np.nan
            if not np.isfinite(cons.get("revenue_estimate_average", np.nan)):
                continue
            d = {"ticker": t, "period_end": r.period_end.date(), "event_date": r.event_date.date() if pd.notna(r.event_date) else "",
                 "consensus_source": src, "revenue": r.revenue, "revenue_consensus": cons["revenue_estimate_average"],
                 "revenue_analysts": cons.get("revenue_estimate_analyst_count", np.nan),
                 "eps_consensus": cons.get("eps_estimate_average", np.nan),
                 "eps_consensus_90d_ago": cons.get("eps_estimate_average_90_days_ago", np.nan),
                 "eps_analysts": cons.get("eps_estimate_analyst_count", np.nan)}
            d["rev_surprise"] = 100 * np.log(r.revenue / d["revenue_consensus"])
            e = eps[(eps.ticker == t) & ((eps.end - r.period_end).abs() <= pd.Timedelta(days=MATCH_DAYS))]
            d["eps"] = e.value_first.iloc[0] if len(e) else np.nan
            before = px[px.index < r.event_date] if pd.notna(r.event_date) else px.iloc[0:0]
            d["price_before"] = before.iloc[-1] if len(before) else np.nan
            d["eps_surprise"] = 100 * (d["eps"] - d["eps_consensus"]) / d["price_before"]
            d["eps_revision_90d"] = 100 * (d["eps_consensus"] - d["eps_consensus_90d_ago"]) / d["price_before"]
            # HRC change quarter on quarter (all known at the period end)
            if i > 0 and 84 <= (r.period_end - g.period_end.iloc[i - 1]).days <= 100:
                for lag in (0, 1):
                    a, b = r[f"hrc_usd_t_L{lag}"], g[f"hrc_usd_t_L{lag}"].iloc[i - 1]
                    d[f"hrc_change_L{lag}"] = 100 * np.log(a / b) if a > 0 and b > 0 else np.nan
            d["spread_sample"] = r.period_end >= pd.Timestamp(SPREAD_FIRST.get(t, "1900-01-01"))
            m = ev[(ev.ticker == t) & (ev.period_end == r.period_end)]
            for c in ("drift_ret", "ann_ret", "H1_fut_combo", "drift_days"):
                d[c] = m[c].iloc[0] if len(m) and c in m else np.nan
            rows.append(d)
    return pd.DataFrame(rows)


def run_tests(q):
    specs = [
        ("A1", "rev_surprise", "hrc_change_L1", True, "analysts vs HRC (window shifted 1 month)", True),
        ("A2", "rev_surprise", "hrc_change_L0", True, "analysts vs HRC (unshifted window)", False),
        ("A3", "eps_surprise", "H1_fut_combo", True, "analysts vs spread model (implied EBITDA change)", False),
        ("B1", "drift_ret", "rev_surprise", False, "drift after revenue surprise", True),
        ("B2", "drift_ret", "eps_surprise", False, "drift after EPS surprise", False),
        ("check", "ann_ret", "rev_surprise", False, "release reaction to revenue surprise (descriptive)", False),
        ("check", "ann_ret", "eps_surprise", False, "release reaction to EPS surprise (descriptive)", False),
    ]
    out = []
    for tid, y, x, spread_only, label, primary in specs:
        d = q.copy()
        if spread_only:
            d = d[d.spread_sample]
        d = d[np.isfinite(d[y].astype(float)) & np.isfinite(d[x].astype(float))]
        if len(d) < 10:
            continue
        cl = pd.to_datetime(d.period_end).dt.to_period("Q").astype(str).values
        b, se, tstat, p, G = cluster_ols(d[y].values.astype(float), d[x].values.astype(float), cl)
        rho, prho = stats.spearmanr(d[x], d[y])
        lo, hi = d[x].quantile([0.025, 0.975])
        _, _, t_w, _, _ = cluster_ols(d[y].values.astype(float), d[x].clip(lo, hi).values.astype(float), cl)
        out.append({"test": tid, "question": label, "y": y, "x": x, "primary": primary, "n": len(d), "clusters": G,
                    "first": min(d.period_end), "last": max(d.period_end), "slope": b, "se": se, "t": tstat, "p": p,
                    "per_sd": b * d[x].std(), "t_winsorized": t_w, "spearman": rho, "spearman_p": prho,
                    "hit_rate": np.mean(np.sign(d[x]) == np.sign(d[y])), "in_family": tid != "check"})
    df = pd.DataFrame(out)
    fam = df.in_family.values
    df["p_bh"] = np.nan
    df.loc[fam, "p_bh"] = bh(df.loc[fam, "p"].values)
    return df


def summary(q, tests):
    s = q.groupby("ticker").agg(quarters=("rev_surprise", "size"), first=("period_end", "min"), last=("period_end", "max"),
                                rev_surprise_mean=("rev_surprise", "mean"), rev_surprise_abs_median=("rev_surprise", lambda v: v.abs().median()),
                                eps_quarters=("eps_surprise", "count"), eps_analysts_median=("eps_analysts", "median")).reset_index()
    src = q.groupby(["ticker", "consensus_source"]).size().unstack(fill_value=0).reset_index()
    L = ["# Consensus tests (roadmap step 3, second part)", "",
         "Generated by `scripts/analysis/consensus_tests.py`. Consensus: Alpha Vantage EARNINGS_ESTIMATES; history before the first daily snapshot has no known fixing date.", "",
         "Surprises: rev_surprise = log(reported / consensus revenue) x 100; eps_surprise = (GAAP diluted EPS - consensus) / price before the release x 100.", "",
         md_table(s, list(s.columns)), "", md_table(src, list(src.columns)), "",
         "## Tests", "", "per_sd: change in y for a one-standard-deviation move in x. Errors clustered by calendar quarter; p_bh across A1-B2. t_winsorized: x clipped at its 2.5th and 97.5th percentiles (outlier check).", "",
         md_table(tests, ["test", "question", "primary", "n", "clusters", "slope", "t", "p", "p_bh", "per_sd", "t_winsorized", "spearman", "hit_rate"]), ""]
    (MARGINS / "consensus_summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    for f in (MARGINS / "periods.csv", MARGINS / "returns_events.csv", AV_FILE):
        if not f.exists():
            print(f"missing {f.relative_to(REPO)}: run margins_earnings.py and fetch_consensus.py first", file=sys.stderr)
            return 1
    q = build()
    q.to_csv(MARGINS / "consensus_quarters.csv", index=False)
    tests = run_tests(q)
    tests.to_csv(MARGINS / "consensus_tests.csv", index=False)
    summary(q, tests)
    print(f"wrote {(MARGINS / 'consensus_summary.md').relative_to(REPO)}: {len(q)} quarters, {len(tests)} tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
