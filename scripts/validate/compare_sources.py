#!/usr/bin/env python3
"""
Compare Yahoo closes (shares_daily.csv) with Alpha Vantage closes
(crosscheck_alphavantage_daily.csv) for the dates both sources cover.

Writes data/processed/crosscheck_report.csv (git-ignored, rebuilt each run) and
prints a summary. Report only: it exits 0 even when mismatches are found, so it
never blocks a refresh. It exits 0 with a warning if an input file is missing.

Usage (from the repo root):
  python3 scripts/validate/compare_sources.py [--tolerance 0.005]
"""
import argparse
import csv
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PRICES = REPO / "data" / "raw" / "prices" / "shares_daily.csv"
CROSS = REPO / "data" / "raw" / "prices" / "crosscheck_alphavantage_daily.csv"
REPORT = REPO / "data" / "processed" / "crosscheck_report.csv"

REPORT_COLUMNS = ["date", "ticker", "yahoo_close", "av_close", "rel_diff", "status"]


def latest_closes(path):
    """Latest retrieved_at per (date, ticker), as float closes. Same rule as the feature builder."""
    best = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            k = (r["date"], r["ticker"])
            if k not in best or r["retrieved_at"] > best[k]["retrieved_at"]:
                best[k] = r
    closes = {}
    for k, r in best.items():
        try:
            closes[k] = float(r["close"])
        except (TypeError, ValueError):
            continue  # empty or non-numeric close: not comparable
    return closes


def main():
    p = argparse.ArgumentParser(description="Compare Yahoo and Alpha Vantage closes.")
    p.add_argument("--tolerance", type=float, default=0.005,
                   help="relative difference that counts as a mismatch (0.005 = 0.5%%)")
    a = p.parse_args()

    missing = [str(x.relative_to(REPO)) for x in (PRICES, CROSS) if not x.exists()]
    if missing:
        print(f"WARN  cannot compare, missing: {', '.join(missing)}", file=sys.stderr)
        return 0

    yahoo = latest_closes(PRICES)
    av = latest_closes(CROSS)
    shared = sorted(set(yahoo) & set(av))

    rows, mismatches = [], []
    for date, ticker in shared:
        y, v = yahoo[(date, ticker)], av[(date, ticker)]
        rel = abs(y - v) / y if y else float("inf")
        status = "MISMATCH" if rel > a.tolerance else "ok"
        row = {"date": date, "ticker": ticker, "yahoo_close": y, "av_close": v,
               "rel_diff": f"{rel:.6f}", "status": status}
        rows.append(row)
        if status == "MISMATCH":
            mismatches.append(row)

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
        w.writeheader()
        w.writerows(rows)

    tickers = sorted({t for _, t in shared})
    print(f"compared {len(shared)} date/ticker pairs across {len(tickers)} ticker(s); "
          f"tolerance {a.tolerance:.2%}")
    if not shared:
        print("WARN  no overlapping dates: check that the Alpha Vantage fetch ran and succeeded")
    print(f"mismatches: {len(mismatches)}")
    for r in mismatches[:20]:
        print(f"WARN  {r['date']} {r['ticker']:6s} yahoo {r['yahoo_close']:.4f}  "
              f"av {r['av_close']:.4f}  diff {float(r['rel_diff']):.2%}")
    if len(mismatches) > 20:
        print(f"WARN  ... {len(mismatches) - 20} more in the report")
    print(f"report: data/processed/{REPORT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
