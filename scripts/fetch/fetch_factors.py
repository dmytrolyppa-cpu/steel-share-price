#!/usr/bin/env python3
"""
Update data/raw/factors/factors_daily.csv (append-only): exchange rates and
regional equity indices, used as control variables in the analysis.

FX:
  - Primary: Federal Reserve H.10 noon buying rates in New York, from FRED (no key).
    H.10 is published weekly (Mondays) with the previous week's daily rates, so
    the latest few days are missing between releases.
  - Cross-check: Yahoo Finance daily FX (same-day, unofficial). Compared with H.10
    by scripts/validate/compare_fx.py. Report only.
  Quote conventions match between the two sources:
    USD/KRW and USD/JPY are local currency per 1 USD; EUR/USD is USD per 1 EUR.

Indices (Yahoo Finance, price index level, no dividends): one per producer region.

Dates: each Yahoo bar is dated in the exchange's own time zone (from the
response's exchangeTimezoneName), not UTC. Yahoo stamps daily FX bars at
midnight London time, which is 23:00 UTC in summer, so a UTC date would put
those bars one day early.

Usage (from the repo root):
  python3 scripts/fetch/fetch_factors.py [--start 2015-01-01]

Exit code: 0 if every series fetched, 2 if some failed, 3 if more than 30% failed.
"""
import argparse
import datetime as dt
import json
import sys
import urllib.parse
from zoneinfo import ZoneInfo

from common import (FACTOR_FILE, SERIES_COLUMNS, SERIES_KEY, append_rows, http_get,
                    now_utc, too_many_failures, write_manifest)
from fetch_inputs import fetch_fred

# series, source, identifier, unit, region, description
SERIES = [
    # FX, primary (Fed H.10 via FRED)
    ("fx_usdkrw_h10", "fred", "DEXKOUS", "KRW per USD", "KR",
     "South Korean won per US dollar, H.10 noon NY"),
    ("fx_usdjpy_h10", "fred", "DEXJPUS", "JPY per USD", "JP",
     "Japanese yen per US dollar, H.10 noon NY"),
    ("fx_eurusd_h10", "fred", "DEXUSEU", "USD per EUR", "EU",
     "US dollars per euro, H.10 noon NY"),
    # FX, cross-check (Yahoo)
    ("fx_usdkrw_yahoo", "yahoo", "KRW=X", "KRW per USD", "KR",
     "South Korean won per US dollar, Yahoo daily close"),
    ("fx_usdjpy_yahoo", "yahoo", "JPY=X", "JPY per USD", "JP",
     "Japanese yen per US dollar, Yahoo daily close"),
    ("fx_eurusd_yahoo", "yahoo", "EURUSD=X", "USD per EUR", "EU",
     "US dollars per euro, Yahoo daily close"),
    # Regional equity indices (Yahoo)
    ("idx_us_sp500", "yahoo", "^GSPC", "index points", "US", "S&P 500"),
    ("idx_eu_stoxx600", "yahoo", "^STOXX", "index points", "EU", "STOXX Europe 600"),
    ("idx_eu_stoxx50", "yahoo", "^STOXX50E", "index points", "EU",
     "EURO STOXX 50 (back-up for STOXX 600)"),
    ("idx_jp_nikkei225", "yahoo", "^N225", "index points", "JP", "Nikkei 225"),
    ("idx_kr_kospi", "yahoo", "^KS11", "index points", "KR", "KOSPI Composite"),
]


def fetch_yahoo_local_close(symbol, start):
    """
    Daily closes from Yahoo's chart endpoint, dated in the exchange's time zone.
    Returns [(date, close)].
    """
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
    p2 = int(dt.datetime.now(dt.timezone.utc).timestamp())
    q = urllib.parse.urlencode({"period1": p1, "period2": p2, "interval": "1d"})
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{q}"
    return parse_yahoo_local_close(json.loads(http_get(url)))


def parse_yahoo_local_close(payload):
    results = payload["chart"]["result"]
    if not results:
        raise ValueError("empty result (symbol may be wrong)")
    r = results[0]
    tz = ZoneInfo(r.get("meta", {}).get("exchangeTimezoneName") or "UTC")
    closes = r["indicators"]["quote"][0].get("close") or []
    out = {}
    for i, ts in enumerate(r.get("timestamp", [])):
        c = closes[i] if i < len(closes) else None
        if c is None:
            continue
        day = dt.datetime.fromtimestamp(ts, tz).date().isoformat()
        out[day] = c  # if two bars land on one date, keep the later one
    if not out:
        raise ValueError("no closing prices returned")
    return sorted(out.items())


def main():
    p = argparse.ArgumentParser(description="Append daily FX and index series.")
    p.add_argument("--start", default="2015-01-01", help="YYYY-MM-DD")
    a = p.parse_args()

    retrieved_at = now_utc()
    failures = []
    for name, src, ident, unit, region, desc in SERIES:
        try:
            if src == "fred":
                pairs = fetch_fred(ident, a.start)
            elif src == "yahoo":
                pairs = fetch_yahoo_local_close(ident, a.start)
            else:
                raise ValueError(f"unknown source {src}")
            rows = [{"date": d, "series": name, "value": v} for d, v in pairs if d >= a.start]
            n = append_rows(FACTOR_FILE, SERIES_COLUMNS, SERIES_KEY, rows, retrieved_at)
            print(f"ok    {name:20s} {ident:12s} fetched {len(rows):5d}  appended {n:5d}")
        except Exception as e:
            failures.append(name)
            print(f"FAIL  {name:20s} {ident:12s} {type(e).__name__}: {e}", file=sys.stderr)

    write_manifest()
    if too_many_failures(len(failures), len(SERIES)):
        print(f"{len(failures)} of {len(SERIES)} series failed, run treated as failed: "
              f"{', '.join(failures)}", file=sys.stderr)
        return 3
    if failures:
        print(f"{len(failures)} series failed: {', '.join(failures)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
