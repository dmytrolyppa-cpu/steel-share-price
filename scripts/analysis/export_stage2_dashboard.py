#!/usr/bin/env python3
"""
Export the Stage 2 results as JSON files for the dashboard's Stage 2 section.

Reads data/processed/stage2/*.csv (run stage2_econometrics.py first) and writes
data/processed/stage2/dashboard/*.json, each as {"rows": [...], "meta": [...]}.
meta carries the code of both scripts, so a reader can see how every number was made.

Usage (from the repo root):
  python3 scripts/analysis/export_stage2_dashboard.py
"""
import datetime as dt
import json
import math
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
IN = REPO / "data" / "processed" / "stage2"
OUT = IN / "dashboard"
REGIONS = {"US": ["NUE", "STLD", "CLF"], "EU": ["MT", "TKA.DE", "SZG.DE"],
           "JP": ["5401.T", "5411.T"], "KR": ["005490.KS", "004020.KS"]}
REGION_OF = {t: r for r, ts in REGIONS.items() for t in ts}


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def write(name, df, source):
    here = Path(__file__).resolve()
    meta = [
        {"label": "stage2_econometrics.py", "value": (here.parent / "stage2_econometrics.py").read_text(encoding="utf-8"),
         "type": "code", "lang": "python"},
        {"label": here.name, "value": here.read_text(encoding="utf-8"), "type": "code", "lang": "python"},
        {"label": "Input", "value": source},
        {"label": "Built", "value": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()},
    ]
    rows = [{k: clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]
    (OUT / name).write_text(json.dumps({"rows": rows, "meta": meta}, allow_nan=False, default=str), encoding="utf-8")
    print(f"wrote {(OUT / name).relative_to(REPO)}: {len(df)} rows")


def main():
    need = ["factor_betas.csv", "panel_betas.csv", "panel_equality.csv", "rolling_betas.csv", "granger.csv", "var_irf.csv"]
    missing = [n for n in need if not (IN / n).exists()]
    if missing:
        print(f"missing {', '.join(missing)}: run scripts/analysis/stage2_econometrics.py first", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    fb = pd.read_csv(IN / "factor_betas.csv")
    fb.insert(2, "region", fb["ticker"].map(REGION_OF))
    write("stage2_factor.json", fb.drop(columns=["start"], errors="ignore").round(4),
          "data/processed/stage2/factor_betas.csv (one row per frequency, producer, model and variable)")

    pb = pd.read_csv(IN / "panel_betas.csv")
    pe = pd.read_csv(IN / "panel_equality.csv")
    write("stage2_panel.json", pb.round(4), "data/processed/stage2/panel_betas.csv")
    write("stage2_panel_equality.json", pe.round(4), "data/processed/stage2/panel_equality.csv")

    rb = pd.read_csv(IN / "rolling_betas.csv")
    rb["region"] = rb["ticker"].map(REGION_OF)
    rr = rb.groupby(["date", "region", "label"], sort=True)["beta"].mean().reset_index()
    write("stage2_rolling_region.json", rr.round(4),
          "data/processed/stage2/rolling_betas.csv, 104-week windows, averaged over each region's producers")

    gr = pd.read_csv(IN / "granger.csv")
    write("stage2_granger.json", gr.round(4), "data/processed/stage2/granger.csv")

    vi = pd.read_csv(IN / "var_irf.csv")
    write("stage2_var.json", vi.round(6), "data/processed/stage2/var_irf.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
