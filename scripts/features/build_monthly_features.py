#!/usr/bin/env python3
"""
Stage 3 feature table: one row per producer and calendar month, every feature known at the
producer's last close of the month, plus the targets (returns over the next 1 and 3 months).

Built on the Stage 2b monthly panel (scripts/analysis/stage2b_steel_economics.py), so the
targets and the steel features are the same as there:
  targets   y_raw_h1, y_excess_h1, y_raw_h3, y_excess_h3: log returns over months t+1..t+h,
            raw or minus beta x regional market (beta from the 36 months to t, at least 24)
Feature groups (nested sets in configs/stage3.yaml):
  F0 market     mkt_ret1 (regional index, month t), fx_ret1 (local currency per USD, strict
                alignment; 0 for USD listings)
  F1 own        ret1 (month t), mom12_1 (months t-11..t-1), vol3 (daily volatility over the
                last 63 trading days, monthly scale)
  F2 steel      1-month returns of SHFE HRC and rebar, Dalian iron ore and coke, CME HRC and
                iron ore (strict alignment), SHFE HRC over 3 months; margin spreads versus their
                12-month average and their 3-month change (Stage 2b)
  F3 regime     VIX (log), Baa minus 10-year and 10-year minus 2-year (percent): level on the
                last FRED date before the producer's last trading day of the month, and the
                change from the month before
  F4 valuation  from fundamentals_monthly.csv (figures public before the month-end date):
                book-to-market, EBITDA/EV, earnings yield, FCF yield, net debt/EV, earnings
                change year on year, days since the last report. Six producers only.

Writes data/processed/stage3/monthly_features.csv and features_quality.md (git-ignored).
Needs data/processed/panel_daily.csv (build_panel.py) and the fundamentals panel.

Usage (from the repo root):
  python3 scripts/features/build_monthly_features.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "analysis"))
import yaml  # noqa: E402
from stage2b_steel_economics import CONFIG as PANEL_CONFIG, monthly_panel  # noqa: E402

OUT = REPO / "data" / "processed" / "stage3"
FUND = REPO / "data" / "processed" / "fundamentals" / "fundamentals_monthly.csv"
RAW_INPUTS = REPO / "data" / "raw" / "inputs" / "inputs_daily.csv"

INPUT_RET1 = {"cn_hrc_ret1": "cn_hrc_shfe", "cn_rebar_ret1": "cn_rebar_shfe", "ore_dce_ret1": "iron_ore_dce",
              "coke_dce_ret1": "coke_dce", "us_hrc_ret1": "us_hrc_futures", "ore_cme_ret1": "iron_ore_futures"}
REGIME = {"vix": ("vix", True), "baa_10y": ("us_baa_10y", False), "term_10y2y": ("us_term_10y2y", False)}


def own_and_market(daily, panel, currency):
    d = daily.sort_values(["ticker", "date"]).copy()
    d["month"] = d["date"].dt.to_period("M").astype(str)
    rows = []
    for t, g in d.groupby("ticker", sort=False):
        g = g.set_index("date")
        vol = g["ret"].rolling(63, min_periods=42).std() * np.sqrt(21)
        gm = g.groupby("month")
        m = pd.DataFrame({"fx_ret1": gm["fx_local__ret_known"].sum(min_count=1),
                          "vol3": vol.groupby(g["month"]).last(),
                          "last_date": gm.apply(lambda x: x.index.max())})
        for k, s in INPUT_RET1.items():
            m[k + "_strict"] = gm[f"{s}__ret_known"].sum(min_count=1)
        m["ticker"] = t
        rows.append(m.reset_index())
    extra = pd.concat(rows, ignore_index=True)
    out = panel.merge(extra, on=["ticker", "month"], how="left")
    out["mkt_ret1"] = out["mkt"]
    out["ret1"] = out["ret"]
    out = out.sort_values(["ticker", "month"])
    out["mom12_1"] = out.groupby("ticker")["ret"].transform(
        lambda s: s.shift(1).rolling(11, min_periods=11).sum())
    usd = out["ticker"].map(currency).eq("USD")
    out.loc[usd, "fx_ret1"] = 0.0                    # USD listings: no currency translation
    for k in INPUT_RET1:
        if k == "cn_hrc_ret1":                       # Stage 2b already has it (same construction)
            out = out.drop(columns=[k + "_strict"])
        else:
            out[k] = out.pop(k + "_strict")
    return out


def regime(out):
    raw = pd.read_csv(RAW_INPUTS, dtype={"value": float})
    raw = raw.sort_values("retrieved_at").drop_duplicates(["date", "series"], keep="last")
    raw["date"] = pd.to_datetime(raw["date"])
    for name, (series, logit) in REGIME.items():
        s = raw[raw.series == series].set_index("date")["value"].sort_index().dropna()
        if logit:
            s = np.log(s[s > 0])
        idx = s.index.values
        pos = np.searchsorted(idx, out["last_date"].values.astype("datetime64[ns]"), side="left") - 1
        lvl = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], np.nan)
        # stale value (no observation in the 10 days before the month end) -> missing
        age = (out["last_date"].values.astype("datetime64[ns]") - idx[np.clip(pos, 0, None)]).astype("timedelta64[D]").astype(float)
        lvl = np.where((pos >= 0) & (age <= 10), lvl, np.nan)
        out[f"{name}_level"] = lvl
        out[f"{name}_chg1"] = out[f"{name}_level"] - out.groupby("ticker")[f"{name}_level"].shift(1)
    return out


def valuation(out):
    f = pd.read_csv(FUND, parse_dates=["date"])
    f["month"] = f["date"].dt.to_period("M").astype(str)
    f = f.sort_values("date").drop_duplicates(["ticker", "month"], keep="last")
    v = pd.DataFrame({"ticker": f.ticker, "month": f.month})
    v["b2m"] = f["equity"] / f["market_cap"]
    v["ebitda_ev"] = f["ebitda_ttm"] / f["ev"]
    v["earnings_yield"] = f["earnings_yield"]
    v["fcf_yield"] = f["fcf_yield"]
    v["netdebt_ev"] = (f["ev"] - f["market_cap"]) / f["ev"]
    v["earnings_change_yoy"] = f["earnings_change_yoy"]
    v["days_since_report"] = f["days_since_report"]
    for c in ["b2m", "ebitda_ev", "netdebt_ev"]:
        v.loc[~np.isfinite(v[c]) | (f["ev"] <= 0).values, c] = np.nan
    v["has_fundamentals"] = 1
    out = out.merge(v, on=["ticker", "month"], how="left")
    out["has_fundamentals"] = out["has_fundamentals"].fillna(0).astype(int)
    return out


def quality(df, feats):
    L = ["# Stage 3 monthly features", "", f"Rows: {len(df)}; producers: {df.ticker.nunique()}; months {df.month.min()} to {df.month.max()}.", "",
         "| feature | first month with a value | share missing (all rows) | producers with values |", "|---|---|---|---|"]
    for c in feats:
        if c not in df:
            continue
        has = df[df[c].notna()]
        L.append(f"| {c} | {has.month.min() if len(has) else '-'} | {df[c].isna().mean():.1%} | {has.ticker.nunique()} |")
    return "\n".join(L) + "\n"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = yaml.safe_load(PANEL_CONFIG.read_text(encoding="utf-8"))
    region = {t: p["region"] for t, p in cfg["producers"].items()}
    currency = {t: p["currency"] for t, p in cfg["producers"].items()}
    daily = pd.read_csv(REPO / "data" / "processed" / "panel_daily.csv", parse_dates=["date"])
    panel = monthly_panel(daily, region)
    out = own_and_market(daily, panel, currency)
    out = regime(out)
    out = valuation(out)
    keep_first = ["month", "ticker", "region", "date", "last_date", "n_days", "beta_mkt",
                  "y_raw_h1", "y_excess_h1", "y_raw_h3", "y_excess_h3", "y_raw_h6", "y_excess_h6"]
    feats = [c for c in out.columns if c not in keep_first and c not in ("ret", "mkt", "date")]
    out = out[keep_first + feats]
    out.to_csv(OUT / "monthly_features.csv", index=False, float_format="%.6g")
    (OUT / "features_quality.md").write_text(quality(out, feats), encoding="utf-8")
    print(f"wrote {(OUT / 'monthly_features.csv').relative_to(REPO)}: {len(out)} rows, {len(feats)} feature columns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
