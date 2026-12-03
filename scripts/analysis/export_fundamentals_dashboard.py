#!/usr/bin/env python3
"""
Export the fundamentals panel as JSON files for the dashboard's fundamentals section.

Reads data/processed/fundamentals/fundamentals_monthly.csv (run build_fundamentals.py
first) and writes data/processed/fundamentals/dashboard/*.json, each as
{"rows": [...], "meta": [...]}; meta carries the code of both scripts.

  fund_monthly.json  per producer and month-end: valuation, leverage, returns and margins
  fund_latest.json   per producer: the latest row, with its report period and filing date

Ratios ending in _pct are in percent.

Usage (from the repo root):
  python3 scripts/analysis/export_fundamentals_dashboard.py
"""
import datetime as dt
import json
import math
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
IN = REPO / "data" / "processed" / "fundamentals"
OUT = IN / "dashboard"
ORDER = ["NUE", "STLD", "CLF", "MT", "5401.T", "5411.T"]
NAMES = {"NUE": "Nucor", "STLD": "Steel Dynamics", "CLF": "Cleveland-Cliffs", "MT": "ArcelorMittal",
         "5401.T": "Nippon Steel", "5411.T": "JFE Holdings"}
PCT = {"earnings_yield": "earnings_yield_pct", "fcf_yield": "fcf_yield_pct", "roe_ttm": "roe_pct",
       "operating_margin_ttm": "op_margin_pct", "shareholder_yield": "shareholder_yield_pct",
       "revenue_growth_yoy": "revenue_growth_pct"}
PLAIN = ["pb", "ev_ebitda", "net_debt_ebitda"]


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def write(name, df, source):
    here = Path(__file__).resolve()
    build = here.parents[1] / "features" / "build_fundamentals.py"
    meta = [{"label": "build_fundamentals.py", "value": build.read_text(encoding="utf-8"), "type": "code", "lang": "python"},
            {"label": here.name, "value": here.read_text(encoding="utf-8"), "type": "code", "lang": "python"},
            {"label": "Input", "value": source},
            {"label": "Built", "value": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()}]
    rows = [{k: clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]
    (OUT / name).write_text(json.dumps({"rows": rows, "meta": meta}, allow_nan=False, default=str), encoding="utf-8")
    print(f"wrote {(OUT / name).relative_to(REPO)}: {len(df)} rows")


def tidy(d):
    out = pd.DataFrame({"ticker": d["ticker"], "company": d["ticker"].map(NAMES), "currency": d["currency"]})
    out["market_cap_bn"] = d["market_cap"] / 1e9
    for c in PLAIN:
        out[c] = d[c]
    for c, new in PCT.items():
        out[new] = 100 * d[c]
    return out


def main():
    src = IN / "fundamentals_monthly.csv"
    if not src.exists():
        print("missing fundamentals_monthly.csv: run scripts/features/build_fundamentals.py first", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    d = pd.read_csv(src, parse_dates=["date", "period_end", "report_date"])
    d = d[d["ticker"].isin(ORDER) & d["market_cap"].notna()]
    d["rank"] = d["ticker"].map({t: i for i, t in enumerate(ORDER)})
    d = d.sort_values(["rank", "date"])

    m = tidy(d)
    m.insert(1, "month", d["date"].dt.strftime("%Y-%m"))
    write("fund_monthly.json", m.round(4), "data/processed/fundamentals/fundamentals_monthly.csv (month-end rows)")

    last = d.groupby("ticker", sort=False).tail(1)
    l = tidy(last)
    l.insert(1, "date", last["date"].dt.strftime("%Y-%m-%d"))
    l["period_end"] = last["period_end"].dt.strftime("%Y-%m-%d")
    l["report_date"] = last["report_date"].dt.strftime("%Y-%m-%d")
    write("fund_latest.json", l.round(4), "data/processed/fundamentals/fundamentals_monthly.csv (latest row per producer)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
