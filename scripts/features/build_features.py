#!/usr/bin/env python3
"""
Build the modelling table from raw data.

Reads data/raw/, uses the latest retrieved_at per (date, key), applies the
missing-value rules from README.md, and writes data/processed/features.csv.
Settings (universe, lookbacks, fill limit, publication lag) come from
configs/features.yaml.

Usage (from the repo root):
  python3 scripts/features/build_features.py [--config configs/features.yaml]

Requires pandas, numpy and pyyaml (see requirements.txt).
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
PRICES = REPO / "data" / "raw" / "prices" / "shares_daily.csv"
INPUTS = REPO / "data" / "raw" / "inputs" / "inputs_daily.csv"
OUT = REPO / "data" / "processed" / "features.csv"


def latest(df, key):
    """Keep the latest retrieved_at per key."""
    df = df.sort_values("retrieved_at")
    return df.drop_duplicates(subset=key, keep="last")


def load_prices(cfg):
    df = pd.read_csv(PRICES, parse_dates=["date"])
    df = latest(df, ["date", "ticker"])
    df = df[df["ticker"].isin(cfg["universe"])]
    field = cfg["price_field"]
    return df.pivot(index="date", columns="ticker", values=field).sort_index()


def load_inputs(cfg):
    df = pd.read_csv(INPUTS, parse_dates=["date"])
    df = latest(df, ["date", "series"])
    wide = df.pivot(index="date", columns="series", values="value").sort_index()
    wide = wide.apply(pd.to_numeric, errors="coerce")
    return wide


def fill_daily(frame, limit):
    """Forward-fill up to `limit` rows. Returns the filled frame and a 0/1 flag frame."""
    filled = frame.ffill(limit=limit)
    flags = (frame.isna() & filled.notna()).astype(int)
    return filled, flags


def apply_publication_lag(monthly, lag_days, index):
    """
    A monthly value dated 1 March becomes usable only on 1 March + lag_days.
    Shift each observation by the lag, then forward-fill onto the daily index.
    """
    shifted = monthly.copy()
    shifted.index = shifted.index + pd.Timedelta(days=lag_days)
    shifted = shifted[~shifted.index.duplicated(keep="last")].sort_index()
    return shifted.reindex(shifted.index.union(index)).ffill().reindex(index)


def main():
    p = argparse.ArgumentParser(description="Build features from raw data.")
    p.add_argument("--config", default=str(REPO / "configs" / "features.yaml"))
    a = p.parse_args()
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))

    prices = load_prices(cfg)
    inputs = load_inputs(cfg)
    if prices.empty:
        print("No price data found. Run scripts/fetch/fetch_prices.py first.", file=sys.stderr)
        return 1

    max_fill = cfg["fill"]["max_ffill_days"]
    index = prices.index  # trading dates of the producers

    # ---- prices: forward-fill with a flag, then returns
    px, px_flags = fill_daily(prices.reindex(index), max_fill)
    feats = {}
    for t in px.columns:
        feats[f"{t}__px"] = px[t]
        feats[f"{t}__ffilled"] = px_flags[t]
    log_px = np.log(px)
    for L in cfg["return_lookbacks"]:
        ret = log_px - log_px.shift(L)
        for t in px.columns:
            feats[f"{t}__ret_{L}d"] = ret[t]
    # Target: next-period log return. Kept in the table, but training code must drop NaNs.
    nxt = log_px.shift(-1) - log_px
    for t in px.columns:
        feats[f"{t}__target_next_ret"] = nxt[t]

    # ---- inputs: daily ones forward-filled; monthly ones published with a lag
    daily_cols = [c for c in cfg["daily_series"] if c in inputs.columns]
    monthly_cols = [c for c in cfg["monthly_series"] if c in inputs.columns]
    missing = [c for c in cfg["daily_series"] + cfg["monthly_series"] if c not in inputs.columns]
    if missing:
        print(f"WARN configured series not in raw data yet: {', '.join(missing)}", file=sys.stderr)

    if daily_cols:
        d_filled, d_flags = fill_daily(inputs[daily_cols].reindex(index.union(inputs.index)).sort_index(), max_fill)
        d_filled = d_filled.reindex(index)
        d_flags = d_flags.reindex(index).fillna(0).astype(int)
        for c in daily_cols:
            feats[f"{c}__value"] = d_filled[c]
            feats[f"{c}__ffilled"] = d_flags[c]
            for L in cfg["input_lookbacks"]:
                feats[f"{c}__chg_{L}d"] = np.log(d_filled[c]) - np.log(d_filled[c].shift(L))

    lag = cfg["monthly_publication_lag_days"]
    for c in monthly_cols:
        monthly = inputs[c].dropna()
        feats[f"{c}__value"] = apply_publication_lag(monthly, lag, index)

    out = pd.DataFrame(feats, index=index)
    out.index.name = "date"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, date_format="%Y-%m-%d")
    print(f"wrote {OUT.relative_to(REPO)}: {out.shape[0]} rows x {out.shape[1]} columns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
