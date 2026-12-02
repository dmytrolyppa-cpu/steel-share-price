#!/usr/bin/env python3
"""
Compare Yahoo FX closes with Fed H.10 noon rates (both in factors_daily.csv)
for the dates both sources cover.

Dating convention. Yahoo's daily FX value dated D is the rate at about
midnight London at the start of D, so it reflects the end of the previous
trading day. Checked on 2015-2026 data: H.10 on day d matches Yahoo on the next
Yahoo date (daily-change correlation 0.65-0.79), not Yahoo on d (about 0.2).
So each H.10 date d is compared with the first Yahoo date after d. The raw file
keeps Yahoo's own dates; this alignment happens here and in feature building.

The two values are still taken at different times (H.10: noon New York; Yahoo:
about 18:00-19:00 New York), so small differences are expected. The default
tolerance is 1.5%.

The script also checks the dating: it compares the median relative difference
with the Yahoo match moved one date back and one date forward. If either fits
better than the expected match, the dating convention has changed.

Writes data/processed/fx_crosscheck_report.csv (git-ignored, rebuilt each run).
Report only: exits 0 even when mismatches are found, and exits 0 with a warning
if the factors file is missing.

Usage (from the repo root):
  python3 scripts/validate/compare_fx.py [--tolerance 0.015]
"""
import argparse
import bisect
import csv
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FACTORS = REPO / "data" / "raw" / "factors" / "factors_daily.csv"
REPORT = REPO / "data" / "processed" / "fx_crosscheck_report.csv"
REPORT_COLUMNS = ["h10_date", "yahoo_date", "pair", "h10", "yahoo", "rel_diff", "status"]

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


def matches(h10, yahoo, shift=0):
    """
    Pairs (h10_date, yahoo_date): each H.10 date d with the first Yahoo date after d,
    moved `shift` Yahoo dates from there (shift=0 is the expected alignment).
    """
    ydates = sorted(yahoo)
    out = []
    for d in sorted(h10):
        i = bisect.bisect_right(ydates, d) + shift
        if 0 <= i < len(ydates):
            out.append((d, ydates[i]))
    return out


def median_rel_diff(h10, yahoo, shift):
    diffs = [abs(yahoo[y] - h10[d]) / h10[d] for d, y in matches(h10, yahoo, shift)]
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
        pairs = matches(h10, yahoo)
        if not pairs:
            print(f"WARN  {pair}: no overlapping dates (did both fetches succeed?)")
            continue
        n_bad = 0
        for d, yd in pairs:
            rel = abs(yahoo[yd] - h10[d]) / h10[d]
            status = "MISMATCH" if rel > a.tolerance else "ok"
            row = {"h10_date": d, "yahoo_date": yd, "pair": pair, "h10": h10[d], "yahoo": yahoo[yd],
                   "rel_diff": f"{rel:.6f}", "status": status}
            rows.append(row)
            if status == "MISMATCH":
                mismatches.append(row)
                n_bad += 1
        m = {s: median_rel_diff(h10, yahoo, s) for s in (-1, 0, 1)}
        shift_note = ""
        if m[0] is not None and any(m[s] is not None and m[s] < m[0] for s in (-1, 1)):
            shift_note = "  WARN dating differs from the expected convention"
        fmt = lambda x: "n/a" if x is None else f"{x:.4%}"
        print(f"{pair}: {len(pairs)} dates, {n_bad} over tolerance; median diff "
              f"shift-1 {fmt(m[-1])}  shift0 {fmt(m[0])}  shift+1 {fmt(m[1])}{shift_note}")

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
        w.writeheader()
        w.writerows(rows)

    print(f"tolerance {a.tolerance:.2%}; mismatches: {len(mismatches)}")
    for r in mismatches[:20]:
        print(f"WARN  h10 {r['h10_date']} / yahoo {r['yahoo_date']} {r['pair']} h10 {r['h10']:.4f}  yahoo {r['yahoo']:.4f}  "
              f"diff {float(r['rel_diff']):.2%}")
    if len(mismatches) > 20:
        print(f"WARN  ... {len(mismatches) - 20} more in the report")
    print(f"report: data/processed/{REPORT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
