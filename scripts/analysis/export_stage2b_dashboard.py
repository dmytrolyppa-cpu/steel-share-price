#!/usr/bin/env python3
"""
Export the Stage 2b results as JSON files for the dashboard's Stage 2b section.

Reads data/processed/stage2b/*.csv (run stage2b_steel_economics.py and stage2b_hrc_lead.py
first) and writes data/processed/stage2b/dashboard/*.json, each as {"rows": [...], "meta": [...]}.
meta carries the code of the scripts, so a reader can see how every number was made.

Usage (from the repo root):
  python3 scripts/analysis/export_stage2b_dashboard.py
"""
import datetime as dt
import json
import math
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
IN = REPO / "data" / "processed" / "stage2b"
OUT = IN / "dashboard"
SCRIPTS = ["stage2b_steel_economics.py", "stage2b_hrc_lead.py"]


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def write(name, df, source):
    here = Path(__file__).resolve()
    meta = [{"label": s, "value": (here.parent / s).read_text(encoding="utf-8"), "type": "code", "lang": "python"}
            for s in SCRIPTS]
    meta += [{"label": here.name, "value": here.read_text(encoding="utf-8"), "type": "code", "lang": "python"},
             {"label": "Input", "value": source},
             {"label": "Built", "value": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()}]
    rows = [{k: clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]
    (OUT / name).write_text(json.dumps({"rows": rows, "meta": meta}, allow_nan=False, default=str), encoding="utf-8")
    print(f"wrote {(OUT / name).relative_to(REPO)}: {len(df)} rows")


def main():
    need = ["weekly_factor.csv", "weekly_granger.csv", "monthly_predictive.csv", "monthly_oos.csv",
            "hrc_lead_by_period.csv", "hrc_lead_grid.csv", "hrc_lead_inputs.csv", "hrc_lead_strategy.csv",
            "hrc_lead_strategy_monthly.csv"] 
    missing = [n for n in need if not (IN / n).exists()]
    if missing:
        print(f"missing {', '.join(missing)}: run stage2b_steel_economics.py and stage2b_hrc_lead.py first",
              file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    wf = pd.read_csv(IN / "weekly_factor.csv")
    wf = wf[(wf["spec"] == "core_cn_hrc") & (wf["var"] == "cn_hrc")]
    chain = pd.read_csv(IN / "weekly_factor.csv").query("spec == 'core_cn_chain'").groupby("ticker")[
        ["r2_gain", "added_joint_p"]].first().rename(columns={"r2_gain": "r2_gain_chain", "added_joint_p": "chain_joint_p"})
    wf = wf.merge(chain, left_on="ticker", right_index=True, how="left")
    write("stage2b_weekly.json", wf[["ticker", "beta", "se", "t", "p", "r2_core", "r2_gain", "r2_gain_chain",
                                     "chain_joint_p", "n"]].round(4),
          "data/processed/stage2b/weekly_factor.csv: China HRC added to the Stage 2 core model, one row per producer")

    gr = pd.read_csv(IN / "weekly_granger.csv")
    cnt = (gr.assign(sig=gr["p_bh"] < 0.05).groupby(["input", "direction", "lags"], sort=False)
           .agg(significant=("sig", "sum"), producers=("ticker", "nunique")).reset_index())
    write("stage2b_granger.json", cnt, "data/processed/stage2b/weekly_granger.csv, counted at adjusted p < 0.05")

    mp = pd.read_csv(IN / "monthly_predictive.csv")
    oos = pd.read_csv(IN / "monthly_oos.csv")
    m = mp[mp["region"] == "All"][["predictor", "label", "group", "target", "horizon_m", "coef_pct", "t", "p", "p_bh",
                                   "months"]]
    m = m.merge(oos[["predictor", "target", "horizon_m", "oos_r2_vs_mean", "cw_p_one_sided", "cw_p_bh"]],
                on=["predictor", "target", "horizon_m"], how="left")
    m["oos_r2_pct"] = 100 * m["oos_r2_vs_mean"]
    write("stage2b_monthly.json", m.drop(columns=["oos_r2_vs_mean"]).round(4),
          "data/processed/stage2b/monthly_predictive.csv (all regions) joined with monthly_oos.csv")

    bp = pd.read_csv(IN / "hrc_lead_by_period.csv")
    write("stage2b_hrc_cases.json", bp.round(4), "data/processed/stage2b/hrc_lead_by_period.csv")

    g = pd.read_csv(IN / "hrc_lead_grid.csv")
    write("stage2b_hrc_grid.json", g.round(4), "data/processed/stage2b/hrc_lead_grid.csv")

    ic = pd.read_csv(IN / "hrc_lead_inputs.csv")
    write("stage2b_hrc_inputs.json", ic.round(4), "data/processed/stage2b/hrc_lead_inputs.csv")

    st = pd.read_csv(IN / "hrc_lead_strategy.csv")
    for c in ("ann_return", "ann_vol", "max_drawdown", "hit_rate", "share_invested"):
        st[f"{c}_pct"] = 100 * st[c]
    write("stage2b_hrc_strategy.json", st.round(4),
          "data/processed/stage2b/hrc_lead_strategy.csv (columns ending _pct are the same values in %)")

    sm = pd.read_csv(IN / "hrc_lead_strategy_monthly.csv")
    sm = sm[(sm["cost_bps"] == 10) | (sm["rule"] == "Buy and hold")].sort_values(["rule", "month"])
    sm["growth"] = sm.groupby("rule")["r"].transform(lambda r: (1 + r).cumprod())
    write("stage2b_hrc_growth.json", sm[["month", "rule", "cost_bps", "r", "growth"]].round(5),
          "data/processed/stage2b/hrc_lead_strategy_monthly.csv; rules at 10 bps per side, buy and hold without "
          "costs; growth of 1 = cumulative product of (1 + monthly return)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
