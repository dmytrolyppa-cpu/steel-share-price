#!/usr/bin/env python3
"""
Sanity checks on the raw data. Run after every update.

Usage (from the repo root):
  python3 scripts/validate/check_data.py

Errors (exit 1): wrong header, bad date or number, duplicate version, price
inconsistency (high < low, close outside high/low, non-positive price),
non-positive FX rate or index level in the factors file.
Rows listed in configs/validation.yaml are accepted for the close-outside-range
rule only, and each one is reported as a warning. Raw files are never edited.
Fundamentals (edgar_facts.csv, edinet_facts.csv, if present): header, duplicate version,
dates and numbers. Filing list (edgar_filings.csv, if present): header, duplicate version,
dates and a non-empty form. Consensus snapshots (consensus_yahoo.csv, if present): header,
duplicate version, dates, and a value that is a number, an ISO date or allowed text.
Warnings (exit 0): accepted exceptions, unused exceptions, stale series, large
calendar gaps, a ticker missing many dates that other tickers have.
"""
import csv
import datetime as dt
import sys
from collections import defaultdict
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
PRICES = REPO / "data" / "raw" / "prices" / "shares_daily.csv"
INPUTS = REPO / "data" / "raw" / "inputs" / "inputs_daily.csv"
PRODUCTS = REPO / "data" / "raw" / "products" / "products_daily.csv"
FACTORS = REPO / "data" / "raw" / "factors" / "factors_daily.csv"
CROSS = REPO / "data" / "raw" / "prices" / "crosscheck_alphavantage_daily.csv"
EXCEPTIONS_FILE = REPO / "configs" / "validation.yaml"
EDGAR = REPO / "data" / "raw" / "fundamentals" / "edgar_facts.csv"
EDINET = REPO / "data" / "raw" / "fundamentals" / "edinet_facts.csv"
FILINGS = REPO / "data" / "raw" / "fundamentals" / "edgar_filings.csv"
FILINGS_COLUMNS = ["date", "ticker", "cik", "accn", "form", "items", "report_date", "acceptance_datetime",
                   "primary_document", "primary_doc_description", "retrieved_at"]
FILINGS_KEY = ["ticker", "accn"]
CONSENSUS = REPO / "data" / "raw" / "consensus" / "consensus_yahoo.csv"
CONSENSUS_AV = REPO / "data" / "raw" / "consensus" / "consensus_alphavantage.csv"
CONSENSUS_COLUMNS = ["date", "ticker", "module", "period", "end_date", "field", "value", "retrieved_at"]
CONSENSUS_KEY = ["ticker", "module", "period", "end_date", "field"]
CONSENSUS_TEXT_FIELDS = {"recommendationKey", "financialCurrency"}
EDGAR_COLUMNS = ["date", "ticker", "cik", "taxonomy", "concept", "unit", "start", "end", "value",
                 "accn", "form", "fy", "fp", "frame", "retrieved_at"]
EDGAR_KEY = ["ticker", "taxonomy", "concept", "unit", "start", "end", "accn"]
EDINET_COLUMNS = ["date", "ticker", "doc_id", "doc_type", "doc_type_code", "period_start", "period_end",
                  "submit_datetime", "element", "context", "unit", "value", "item_name", "retrieved_at"]
EDINET_KEY = ["ticker", "doc_id", "element", "context", "unit"]

PRICE_COLUMNS = ["date", "ticker", "open", "high", "low", "close", "adj_close", "volume", "retrieved_at"]
CROSS_COLUMNS = ["date", "ticker", "open", "high", "low", "close", "volume", "retrieved_at"]
SERIES_COLUMNS = ["date", "series", "value", "retrieved_at"]
STALE_DAYS = 7          # warn if a series' last date is older than this many calendar days
# Series published with a known delay get a longer allowance. Fed H.10 FX rates
# come out weekly (Mondays) with the previous week's data, so up to ~10 days old is normal.
STALE_DAYS_BY_SUFFIX = {"_h10": 12}
MAX_GAP_DAYS = 5        # warn on calendar gaps longer than this in a ticker's history
MISSING_SHARE = 0.05    # warn if a ticker lacks more than this share of the union of dates

errors, warnings = [], []
price_exceptions = []   # from configs/validation.yaml
accepted = []           # messages for rows that an exception let through


def load_exceptions():
    """Known bad price rows. Each entry needs ticker, date, close and a reason."""
    if not EXCEPTIONS_FILE.exists():
        return []
    cfg = yaml.safe_load(EXCEPTIONS_FILE.read_text(encoding="utf-8")) or {}
    out = []
    for e in cfg.get("price_range_exceptions") or []:
        for key in ("ticker", "date", "close", "reason"):
            if key not in e:
                raise ValueError(f"{EXCEPTIONS_FILE.name}: exception missing '{key}': {e}")
        out.append({"ticker": str(e["ticker"]), "date": str(e["date"]),
                    "close": float(e["close"]), "reason": str(e["reason"]), "used": False})
    return out


def find_exception(ticker, date, close):
    """An exception applies only to the same ticker, date and close value."""
    for ex in price_exceptions:
        if ex["ticker"] == ticker and ex["date"] == date and abs(ex["close"] - close) < 1e-9:
            return ex
    return None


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


def check_facts(rows, name, date_cols):
    """Fundamentals: filing date and period dates parse, value is a number, end not after filing."""
    bad = 0
    for r in rows:
        try:
            filed = parse_date(r["date"])
            for c in date_cols:
                if r[c]:
                    parse_date(r[c])
            float(r["value"])
        except (ValueError, KeyError):
            bad += 1
            if bad <= 5:
                err(f"{name}: bad date or value in {dict((k, r.get(k)) for k in ['date', 'ticker', 'value'] + date_cols)}")
            continue
        end = r.get("end") or r.get("period_end")
        if end and parse_date(end) > filed + dt.timedelta(days=400):
            warn(f"{name}: period end {end} long after filing {r['date']} ({r['ticker']})")
    if bad > 5:
        err(f"{name}: {bad} rows with a bad date or value in total")


def check_filings(rows):
    """Filing list: filing date and report date parse, form present."""
    bad = 0
    for r in rows:
        try:
            parse_date(r["date"])
            if r["report_date"]:
                parse_date(r["report_date"])
            if not r["form"] or not r["accn"]:
                raise ValueError("empty form or accession")
        except (ValueError, KeyError):
            bad += 1
            if bad <= 5:
                err(f"edgar filings: bad row {dict((k, r.get(k)) for k in ['date', 'ticker', 'accn', 'form'])}")
    if bad > 5:
        err(f"edgar filings: {bad} bad rows in total")


def check_consensus(rows, name="consensus"):
    """Consensus snapshots: dates parse; value is a number, an ISO date (earnings dates) or allowed text."""
    bad = 0
    for r in rows:
        try:
            parse_date(r["date"])
            if r["end_date"]:
                parse_date(r["end_date"])
            v = r["value"]
            if r["field"] in CONSENSUS_TEXT_FIELDS:
                if not v:
                    raise ValueError("empty text value")
            elif r["field"].startswith("earningsDate."):
                parse_date(v)
            else:
                float(v)
        except (ValueError, KeyError):
            bad += 1
            if bad <= 5:
                err(f"{name}: bad row {dict((k, r.get(k)) for k in ['date', 'ticker', 'field', 'value'])}")
    if bad > 5:
        err(f"{name}: {bad} bad rows in total")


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
            ex = find_exception(r["ticker"], r["date"], c)
            if ex is None:
                err(f"prices line {i} {r['ticker']} {r['date']}: close {c} outside [{l}, {h}]")
            else:
                ex["used"] = True
                accepted.append(f"{r['ticker']} {r['date']} close {c} accepted by exception: {ex['reason']}")
        if v is not None and v < 0:
            err(f"prices line {i} {r['ticker']} {r['date']}: negative volume")


def check_crosscheck(rows):
    """Cross-check file: no adj_close column, otherwise the same basic price rules."""
    for i, r in enumerate(rows, start=2):
        try:
            parse_date(r["date"])
        except ValueError:
            err(f"crosscheck line {i}: bad date {r['date']!r}")
            continue
        try:
            h, l, c, v = (parse_float(r[k]) for k in ["high", "low", "close", "volume"])
        except ValueError:
            err(f"crosscheck line {i}: non-numeric value")
            continue
        if c is not None and c <= 0:
            err(f"crosscheck line {i} {r['ticker']} {r['date']}: non-positive close {c}")
        if h is not None and l is not None and h < l:
            err(f"crosscheck line {i} {r['ticker']} {r['date']}: high {h} < low {l}")
        if v is not None and v < 0:
            err(f"crosscheck line {i} {r['ticker']} {r['date']}: negative volume")


def check_series(rows, key_col, name, positive=False):
    """positive=True: values must be > 0 (FX rates, index levels). Power prices can be negative, so inputs do not use it."""
    for i, r in enumerate(rows, start=2):
        try:
            parse_date(r["date"])
        except ValueError:
            err(f"{name} line {i}: bad date {r['date']!r}")
            continue
        try:
            v = parse_float(r["value"])
        except ValueError:
            err(f"{name} line {i}: non-numeric value {r['value']!r} for {r[key_col]}")
            continue
        if positive and v is not None and v <= 0:
            err(f"{name} line {i} {r[key_col]} {r['date']}: non-positive value {v}")


def stale_limit(key):
    for suffix, days in STALE_DAYS_BY_SUFFIX.items():
        if key.endswith(suffix):
            return days
    return STALE_DAYS


def check_freshness_and_gaps(latest, key_idx, label, today):
    per_key = defaultdict(list)
    for k, r in latest.items():
        per_key[k[key_idx]].append(parse_date(r["date"]))
    for key, dates in sorted(per_key.items()):
        last = max(dates)
        limit = stale_limit(key)
        if (today - last).days > limit:
            warn(f"{label} {key}: last date {last} is more than {limit} days old")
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
    price_exceptions.extend(load_exceptions())

    price_rows = read(PRICES, PRICE_COLUMNS)
    if price_rows:
        check_duplicates(price_rows, ["date", "ticker"], "prices")
        check_prices(price_rows)
        latest = latest_versions(price_rows, ["date", "ticker"])
        check_freshness_and_gaps(latest, 1, "prices", today)
        check_missing_shares(latest, "prices")
        print(f"prices:   {len(price_rows)} rows, {len({r['ticker'] for r in price_rows})} tickers")

    cross_rows = read(CROSS, CROSS_COLUMNS)
    if cross_rows:
        check_duplicates(cross_rows, ["date", "ticker"], "crosscheck")
        check_crosscheck(cross_rows)
        print(f"crosscheck: {len(cross_rows)} rows, {len({r['ticker'] for r in cross_rows})} tickers")

    for path, label, positive in [(INPUTS, "inputs", False), (PRODUCTS, "products", False),
                                  (FACTORS, "factors", True)]:
        rows = read(path, SERIES_COLUMNS)
        if rows:
            check_duplicates(rows, ["date", "series"], label)
            check_series(rows, "series", label, positive=positive)
            latest = latest_versions(rows, ["date", "series"])
            check_freshness_and_gaps(latest, 1, label, today)
            print(f"{label}: {len(rows)} rows, {len({r['series'] for r in rows})} series")

    for path, label, columns, key, date_cols in [
            (EDGAR, "edgar facts", EDGAR_COLUMNS, EDGAR_KEY, ["start", "end"]),
            (EDINET, "edinet facts", EDINET_COLUMNS, EDINET_KEY, ["period_start", "period_end"])]:
        if not path.exists():
            continue                    # optional: created by the fundamentals fetchers
        rows = read(path, columns)
        if rows:
            check_duplicates(rows, key, label)
            check_facts(rows, label, date_cols)
            print(f"{label}: {len(rows)} rows, {len({r['ticker'] for r in rows})} tickers")

    if FILINGS.exists():                # optional: created by fetch_filings_edgar.py
        rows = read(FILINGS, FILINGS_COLUMNS)
        if rows:
            check_duplicates(rows, FILINGS_KEY, "edgar filings")
            check_filings(rows)
            print(f"edgar filings: {len(rows)} rows, {len({r['ticker'] for r in rows})} tickers")

    for path, label in [(CONSENSUS, "consensus yahoo"), (CONSENSUS_AV, "consensus alphavantage")]:
        if not path.exists():           # optional: created by fetch_consensus.py
            continue
        rows = read(path, CONSENSUS_COLUMNS)
        if rows:
            check_duplicates(rows, CONSENSUS_KEY, label)
            check_consensus(rows, label)
            print(f"{label}: {len(rows)} rows, {len({r['ticker'] for r in rows})} tickers")

    for msg in accepted:
        warn(msg)
    for ex in price_exceptions:
        if not ex["used"]:
            warn(f"unused exception in {EXCEPTIONS_FILE.name}: {ex['ticker']} {ex['date']} close {ex['close']}; remove it or check it")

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
