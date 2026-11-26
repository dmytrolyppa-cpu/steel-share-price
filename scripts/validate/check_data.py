#!/usr/bin/env python3
"""
Sanity checks on the raw data. Run after every update.

Usage (from the repo root):
  python3 scripts/validate/check_data.py

Errors (exit 1): wrong header, bad date or number, duplicate version, price
inconsistency (high < low, close outside high/low, non-positive price).
Warnings (exit 0): stale series, large calendar gaps, a ticker missing many
dates that other tickers have.
"""
import csv
import datetime as dt
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PRICES = REPO / "data" / "raw" / "prices" / "shares_daily.csv"
INPUTS = REPO / "data" / "raw" / "inputs" / "inputs_daily.csv"
PRODUCTS = REPO / "data" / "raw" / "products" / "products_daily.csv"

PRICE_COLUMNS = ["date", "ticker", "open", "high", "low", "close", "adj_close", "volume", "retrieved_at"]
SERIES_COLUMNS = ["date", "series", "value", "retrieved_at"]
STALE_DAYS = 7          # warn if a series' last date is older than this many calendar days
MAX_GAP_DAYS = 5        # warn on calendar gaps longer than this in a ticker's history
MISSING_SHARE = 0.05    # warn if a ticker lacks more than this share of the union of dates

errors, warnings = [], []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def parse_date(s):
    return dt.date.fromisoformat(s)


def parse_float(s):
    return None if s == "" else float(s)


def read(path, columns):
    if not path.exists():
        warn(f"{path.relative_to(REPO)} does not exist yet")
        return []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != columns:
            err(f"{path.name}: header {reader.fieldnames} != expected {columns}")
            return []
        return list(reader)


def latest_versions(rows, key):
    """Keep the latest retrieved_at per key, the same rule the feature builder uses."""
    best = {}
    for r in rows:
        k = tuple(r[c] for c in key)
        if k not in best or r["retrieved_at"] > best[k]["retrieved_at"]:
            best[k] = r
    return best


def check_duplicates(rows, key, name):
    seen = set()
    for r in rows:
        k = tuple(r[c] for c in key) + (r["retrieved_at"],)
        if k in seen:
            err(f"{name}: duplicate version {k}")
        seen.add(k)


def check_prices(rows):
    for i, r in enumerate(rows, start=2):
        try:
            parse_date(r["date"])
        except ValueError:
            err(f"prices line {i}: bad date {r['date']!r}")
            continue
        try:
            o, h, l, c, a, v = (parse_float(r[k]) for k in ["open", "high", "low", "close", "adj_close", "volume"])
        except ValueError:
            err(f"prices line {i}: non-numeric value")
            continue
        if c is not None and c <= 0:
            err(f"prices line {i} {r['ticker']} {r['date']}: non-positive close {c}")
        if a is not None and a <= 0:
            err(f"prices line {i} {r['ticker']} {r['date']}: non-positive adj_close {a}")
        if h is not None and l is not None and h < l:
            err(f"prices line {i} {r['ticker']} {r['date']}: high {h} < low {l}")
        if c is not None and h is not None and l is not None and not (l - 1e-9 <= c <= h + 1e-9):
            err(f"prices line {i} {r['ticker']} {r['date']}: close {c} outside [{l}, {h}]")
        if v is not None and v < 0:
            err(f"prices line {i} {r['ticker']} {r['date']}: negative volume")


def check_series(rows, key_col, name):
    for i, r in enumerate(rows, start=2):
        try:
            parse_date(r["date"])
        except ValueError:
            err(f"{name} line {i}: bad date {r['date']!r}")
            continue
        try:
            parse_float(r["value"])
        except ValueError:
            err(f"{name} line {i}: non-numeric value {r['value']!r} for {r[key_col]}")


def check_freshness_and_gaps(latest, key_idx, label, today):
    per_key = defaultdict(list)
    for k, r in latest.items():
        per_key[k[key_idx]].append(parse_date(r["date"]))
    for key, dates in sorted(per_key.items()):
        last = max(dates)
        if (today - last).days > STALE_DAYS:
            warn(f"{label} {key}: last date {last} is more than {STALE_DAYS} days old")
    return per_key


def check_missing_shares(latest, label):
    dates_by_key = defaultdict(set)
    for k, r in latest.items():
        dates_by_key[k[1]].add(parse_date(r["date"]))
    union = set().union(*dates_by_key.values()) if dates_by_key else set()
    if not union:
        return
    for key, dates in sorted(dates_by_key.items()):
        missing = union - dates
        share = len(missing) / len(union)
        if share > MISSING_SHARE:
            warn(f"{label} {key}: missing {len(missing)} of {len(union)} dates ({share:.1%})")
        ordered = sorted(dates)
        for a, b in zip(ordered, ordered[1:]):
            if (b - a).days > MAX_GAP_DAYS:
                warn(f"{label} {key}: calendar gap {a} to {b} ({(b - a).days} days)")
                break


def main():
    today = dt.date.today()

    price_rows = read(PRICES, PRICE_COLUMNS)
    if price_rows:
        check_duplicates(price_rows, ["date", "ticker"], "prices")
        check_prices(price_rows)
        latest = latest_versions(price_rows, ["date", "ticker"])
        check_freshness_and_gaps(latest, 1, "prices", today)
        check_missing_shares(latest, "prices")
        print(f"prices:   {len(price_rows)} rows, {len({r['ticker'] for r in price_rows})} tickers")

    for path, label in [(INPUTS, "inputs"), (PRODUCTS, "products")]:
        rows = read(path, SERIES_COLUMNS)
        if rows:
            check_duplicates(rows, ["date", "series"], label)
            check_series(rows, "series", label)
            latest = latest_versions(rows, ["date", "series"])
            check_freshness_and_gaps(latest, 1, label, today)
            print(f"{label}: {len(rows)} rows, {len({r['series'] for r in rows})} series")

    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}", file=sys.stderr)
    if errors:
        print(f"{len(errors)} error(s), {len(warnings)} warning(s)", file=sys.stderr)
        return 1
    print(f"OK, {len(warnings)} warning(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
