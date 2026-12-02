#!/usr/bin/env python3
"""
Compare Yahoo FX closes with Fed H.10 noon rates (both in factors_daily.csv)
for the dates both sources cover.

The two sources are fixed at different times of day (H.10: noon New York;
Yahoo: around midnight London), so small differences are expected. The default
tolerance is 1.5%.

The script also checks the dating: it compares the median absolute difference
with Yahoo shifted one day back and one day forward. If either shift fits better
than no shift, one source is probably dated a day off.

Writes data/processed/fx_crosscheck_report.csv (git-ignored, rebuilt each run).
Report only: exits 0 even when mismatches are found, and exits 0 with a warning
if the factors file is missing.

Usage (from the repo root):
  python3 scripts/validate/compare_fx.py [--tolerance 0.015]
"""
import argparse
import csv
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FACTORS = REPO / "data" / "raw" / "factors" / "factors_daily.csv"
REPORT = REPO / "data" / "processed" / "fx_crosscheck_report.csv"
REPORT_COLUMNS = ["date", "pair", "h10", "yahoo", "rel_diff", "status"]

# pair label -> (primary series, cross-check series)
PAIRS = {
    "USDKRW": ("fx_usdkrw_h10", "fx_usdkrw_yahoo"),
    "USDJPY": ("fx_usdjpy_h10", "fx_usdjpy_yahoo"),
    "EURUSD": ("fx_eurusd_h10", "fx_eurusd_yahoo"),
}


def latest_values(path):
    """Latest retrieved_at per (date, series), as floats."""
    best = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            k = (r["date"], r["series"])
            if k not in best or r["retrieved_at"] > best[k]["retrieved_at"]:
                best[k] = r
    out = {}
    for (d, s), r in best.items():
        try:
            out.setdefault(s, {})[d] = float(r["value"])
        except (TypeError, ValueError):
            continue
    return out


def median_abs_diff(h10, yahoo, shift):
    """Median relative difference when each H.10 date is matched to the Yahoo date `shift` positions later."""
    ydates = sorted(yahoo)
    pos = {d: i for i, d in enumerate(ydates)}
    diffs = []
    for d, h in h10.items():
        i = pos.get(d)
        if i is None or not (0 <= i + shift < len(ydates)):
            continue
        diffs.append(abs(yahoo[ydates[i + shift]] - h) / h)
    return statistics.median(diffs) if diffs else None


def main():
    p = argparse.ArgumentParser(description="Compare Yahoo FX with Fed H.10 rates.")
    p.add_argument("--tolerance", type=float, default=0.015,
                   help="relative difference that counts as a mismatch (0.015 = 1.5%%)")
    a = p.parse_args()

    if not FACTORS.exists():
        print(f"WARN  cannot compare, missing: {FACTORS.relative_to(REPO)}", file=sys.stderr)
        return 0
    vals = latest_values(FACTORS)

    rows, mismatches = [], []
    for pair, (s_h10, s_y) in PAIRS.items():
        h10, yahoo = vals.get(s_h10, {}), vals.get(s_y, {})
        shared = sorted(set(h10) & set(yahoo))
        if not shared:
            print(f"WARN  {pair}: no overlapping dates (did both fetches succeed?)")
            continue
        n_bad = 0
        for d in shared:
            rel = abs(yahoo[d] - h10[d]) / h10[d]
            status = "MISMATCH" if rel > a.tolerance else "ok"
            row = {"date": d, "pair": pair, "h10": h10[d], "yahoo": yahoo[d],
                   "rel_diff": f"{rel:.6f}", "status": status}
            rows.append(row)
            if status == "MISMATCH":
                mismatches.append(row)
                n_bad += 1
        m = {s: median_abs_diff(h10, yahoo, s) for s in (-1, 0, 1)}
        shift_note = ""
        if m[0] is not None and any(m[s] is not None and m[s] < m[0] for s in (-1, 1)):
            shift_note = "  WARN dating looks shifted by one day"
        fmt = lambda x: "n/a" if x is None else f"{x:.4%}"
        print(f"{pair}: {len(shared)} dates, {n_bad} over tolerance; median diff "
              f"shift-1 {fmt(m[-1])}  shift0 {fmt(m[0])}  shift+1 {fmt(m[1])}{shift_note}")

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
        w.writeheader()
        w.writerows(rows)

    print(f"tolerance {a.tolerance:.2%}; mismatches: {len(mismatches)}")
    for r in mismatches[:20]:
        print(f"WARN  {r['date']} {r['pair']} h10 {r['h10']:.4f}  yahoo {r['yahoo']:.4f}  "
              f"diff {float(r['rel_diff']):.2%}")
    if len(mismatches) > 20:
        print(f"WARN  ... {len(mismatches) - 20} more in the report")
    print(f"report: data/processed/{REPORT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
