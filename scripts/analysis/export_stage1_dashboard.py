#!/usr/bin/env python3
"""
Export the Stage 1 results as JSON files for the Stage 1 dashboard.

Reads data/processed/stage1/*.csv (run stage1_correlations.py first) and writes
data/processed/stage1/dashboard/*.json, each as {"rows": [...], "meta": [...]}.
meta carries the code of both scripts, so a reader can see how every number was made.

Usage (from the repo root):
  python3 scripts/analysis/export_stage1_dashboard.py
"""
import datetime as dt
import json
import math
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
IN = REPO / "data" / "processed" / "stage1"
OUT = IN / "dashboard"
REGIONS = {"US": ["NUE", "STLD", "CLF"], "EU": ["MT", "TKA.DE", "SZG.DE"],
           "JP": ["5401.T", "5411.T"], "KR": ["005490.KS", "004020.KS"]}
REGION_OF = {t: r for r, ts in REGIONS.items() for t in ts}


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def rows_of(df):
    return [{k: clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]


def write(name, df, meta_extra):
    here = Path(__file__).resolve()
    meta = [
        {"label": "stage1_correlations.py", "value": (here.parent / "stage1_correlations.py").read_text(encoding="utf-8"),
         "type": "code", "lang": "python"},
        {"label": here.name, "value": here.read_text(encoding="utf-8"), "type": "code", "lang": "python"},
        {"label": "Input", "value": meta_extra},
        {"label": "Built", "value": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()},
    ]
    (OUT / name).write_text(json.dumps({"rows": rows_of(df), "meta": meta}, allow_nan=False), encoding="utf-8")
    print(f"wrote {(OUT / name).relative_to(REPO)}: {len(df)} rows")


def main():
    need = ["corr_full.csv", "rolling.csv", "leadlag.csv", "corr_periods.csv"]
    if not all((IN / n).exists() for n in need):
        print("Stage 1 results not found: run scripts/analysis/stage1_correlations.py first", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    corr = pd.read_csv(IN / "corr_full.csv")
    corr.insert(2, "region", corr["ticker"].map(REGION_OF))
    write("stage1_corr.json", corr.round(4),
          "data/processed/stage1/corr_full.csv (one row per frequency, producer and input)")

    roll = pd.read_csv(IN / "rolling.csv")
    roll["region"] = roll["ticker"].map(REGION_OF)
    rr = roll.groupby(["date", "region", "input"], sort=True)[["raw", "mkt_adj"]].mean().reset_index()
    write("stage1_rolling_region.json", rr.round(4),
          "data/processed/stage1/rolling.csv, 52-week windows, averaged over each region's producers")

    ll = pd.read_csv(IN / "leadlag.csv")
    ll["region"] = ll["ticker"].map(REGION_OF)
    lr = ll.groupby(["freq", "region", "input", "k"], sort=False)[["raw", "mkt_adj", "band"]].mean().reset_index()
    write("stage1_leadlag_region.json", lr.round(4),
          "data/processed/stage1/leadlag.csv, averaged over each region's producers")

    per = pd.read_csv(IN / "corr_periods.csv")
    per["region"] = per["ticker"].map(REGION_OF)
    pr = per.groupby(["region", "input", "period"], sort=False)[["raw", "mkt_adj"]].mean().reset_index()
    write("stage1_periods_region.json", pr.round(4),
          "data/processed/stage1/corr_periods.csv, weekly, averaged over each region's producers")

    if (IN / "corr_monthly.csv").exists():
        mo = pd.read_csv(IN / "corr_monthly.csv")
        mo.insert(1, "region", mo["ticker"].map(REGION_OF))
        write("stage1_monthly.json", mo.round(4),
              "data/processed/stage1/corr_monthly.csv (one row per producer, monthly series and lag)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
