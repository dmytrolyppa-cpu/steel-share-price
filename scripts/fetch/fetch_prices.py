#!/usr/bin/env python3
"""
Update data/raw/prices/shares_daily.csv (append-only) for the 10 producers.

Usage (from the repo root):
  python3 scripts/fetch/fetch_prices.py [--start 2015-01-01]

Exit code: 0 if every ticker fetched, 2 if some failed (the rest are still appended),
3 if more than 30% failed (the run should be treated as failed).
Transient errors (HTTP 429, 5xx, network) are retried with backoff in common.http_get.
"""
import argparse
import datetime as dt
import json
import sys
import urllib.parse

from common import PRICE_COLUMNS, PRICE_FILE, PRICE_KEY, append_rows, http_get, now_utc, too_many_failures, write_manifest

# ticker (Yahoo symbol), company, region, currency
EQUITIES = [
    ("NUE", "Nucor", "US", "USD"),
    ("STLD", "Steel Dynamics", "US", "USD"),
    ("CLF", "Cleveland-Cliffs", "US", "USD"),
    ("MT", "ArcelorMittal (NYSE listing)", "EU", "USD"),
    ("TKA.DE", "thyssenkrupp", "EU", "EUR"),
    ("SZG.DE", "Salzgitter", "EU", "EUR"),
    ("5401.T", "Nippon Steel", "JP", "JPY"),
    ("5411.T", "JFE Holdings", "JP", "JPY"),
    ("005490.KS", "POSCO Holdings", "KR", "KRW"),
    ("004020.KS", "Hyundai Steel", "KR", "KRW"),
]


def fetch_ohlcv(symbol, start):
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
    p2 = int(dt.datetime.now(dt.timezone.utc).timestamp())
    q = urllib.parse.urlencode({"period1": p1, "period2": p2, "interval": "1d", "events": "history"})
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{q}"
    results = json.loads(http_get(url))["chart"]["result"]
    if not results:
        raise ValueError("empty result (symbol may be wrong)")
    r = results[0]
    quote = r["indicators"]["quote"][0]
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose", [])

    def at(values, i):
        return values[i] if values and i < len(values) else None

    rows = []
    for i, ts in enumerate(r.get("timestamp", [])):
        close = at(quote.get("close"), i)
        if close is None:
            continue
        # Asian exchanges open at 00:00 UTC, so the UTC date is the trading date.
        day = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()
        rows.append({
            "date": day, "ticker": symbol,
            "open": at(quote.get("open"), i), "high": at(quote.get("high"), i),
            "low": at(quote.get("low"), i), "close": close,
            "adj_close": at(adj, i), "volume": at(quote.get("volume"), i),
        })
    if not rows:
        raise ValueError("no closing prices returned")
    return rows


def main():
    p = argparse.ArgumentParser(description="Append daily producer prices.")
    p.add_argument("--start", default="2015-01-01", help="YYYY-MM-DD")
    a = p.parse_args()

    retrieved_at = now_utc()
    failures = []
    for ticker, company, region, ccy in EQUITIES:
        try:
            rows = [r for r in fetch_ohlcv(ticker, a.start) if r["date"] >= a.start]
            n = append_rows(PRICE_FILE, PRICE_COLUMNS, PRICE_KEY, rows, retrieved_at)
            print(f"ok    {ticker:10s} {company:30s} fetched {len(rows):5d}  appended {n:5d}")
        except Exception as e:
            failures.append(ticker)
            print(f"FAIL  {ticker:10s} {type(e).__name__}: {e}", file=sys.stderr)

    write_manifest()
    if too_many_failures(len(failures), len(EQUITIES)):
        print(f"{len(failures)} of {len(EQUITIES)} tickers failed, run treated as failed: "
              f"{', '.join(failures)}", file=sys.stderr)
        return 3
    if failures:
        print(f"{len(failures)} ticker(s) failed: {', '.join(failures)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
