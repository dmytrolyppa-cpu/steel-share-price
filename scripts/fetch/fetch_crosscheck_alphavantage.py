#!/usr/bin/env python3
"""
Cross-check source: recent daily closes from Alpha Vantage (free key) into
data/raw/prices/crosscheck_alphavantage_daily.csv (append-only).

Scope, so it is not mistaken for a second history:
- Compact output only: the last 100 trading days (the free tier's limit).
- Unadjusted closes, as the Yahoo close in shares_daily.csv is unadjusted.
- No adj_close. Alpha Vantage's adjusted daily series is premium-only.

Needs ALPHAVANTAGE_API_KEY in the environment. Free tier: 25 requests per day,
5 per minute. Only tickers with a verified symbol in AV_SYMBOLS are requested.

Usage (from the repo root):
  export ALPHAVANTAGE_API_KEY=...
  python3 scripts/fetch/fetch_crosscheck_alphavantage.py

Exit code: 0 if every mapped ticker fetched, 2 if any failed or no key is set.
This script is report-only in the pipeline: a failure must not block the commit.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse

from common import CROSSCHECK_COLUMNS, CROSSCHECK_FILE, CROSSCHECK_KEY, append_rows, http_get, now_utc, write_manifest

# Yahoo ticker (as in shares_daily.csv) -> Alpha Vantage symbol.
# Only verified mappings are listed. To add one: look up the symbol with Alpha
# Vantage's SYMBOL_SEARCH function, compare a few closes with the Yahoo file,
# then add the line here.
AV_SYMBOLS = {
    "NUE": "NUE",   # Nucor, US
    "STLD": "STLD", # Steel Dynamics, US
    "CLF": "CLF",   # Cleveland-Cliffs, US
    "MT": "MT",     # ArcelorMittal, NYSE listing
}

CALL_GAP_SECONDS = 13  # free tier allows 5 requests per minute


def fetch_daily(ticker, symbol, api_key):
    q = urllib.parse.urlencode({
        "function": "TIME_SERIES_DAILY",
        "symbol": symbol,
        "outputsize": "compact",
        "apikey": api_key,
    })
    data = json.loads(http_get(f"https://www.alphavantage.co/query?{q}"))
    if "Error Message" in data:
        raise ValueError(f"symbol rejected: {str(data['Error Message'])[:120]}")
    notice = data.get("Note") or data.get("Information")
    if notice:
        raise ValueError(f"rate limit or key issue: {str(notice)[:160]}")
    series = data.get("Time Series (Daily)")
    if not series:
        raise ValueError("no 'Time Series (Daily)' in response")
    rows = []
    for day, v in series.items():
        rows.append({
            "date": day, "ticker": ticker,
            "open": v["1. open"], "high": v["2. high"], "low": v["3. low"],
            "close": v["4. close"], "volume": v["5. volume"],
        })
    if not rows:
        raise ValueError("empty series")
    return rows


def main():
    argparse.ArgumentParser(description="Append recent Alpha Vantage closes for cross-checking.").parse_args()
    api_key = os.environ.get("ALPHAVANTAGE_API_KEY", "")
    if not api_key:
        print("ALPHAVANTAGE_API_KEY not set; cross-check skipped.", file=sys.stderr)
        return 2

    retrieved_at = now_utc()
    failures = []
    for i, (ticker, symbol) in enumerate(AV_SYMBOLS.items()):
        if i:
            time.sleep(CALL_GAP_SECONDS)
        try:
            rows = fetch_daily(ticker, symbol, api_key)
            n = append_rows(CROSSCHECK_FILE, CROSSCHECK_COLUMNS, CROSSCHECK_KEY, rows, retrieved_at)
            print(f"ok    {ticker:10s} AV {symbol:10s} fetched {len(rows):4d}  appended {n:4d}")
        except Exception as e:
            failures.append(ticker)
            print(f"FAIL  {ticker:10s} AV {symbol:10s} {type(e).__name__}: {e}", file=sys.stderr)

    write_manifest()
    if failures:
        print(f"{len(failures)} ticker(s) failed: {', '.join(failures)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
