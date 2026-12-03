#!/usr/bin/env python3
"""
Save a snapshot of analyst consensus for the 10 producers from Yahoo Finance, so that a
revision history builds up over time (Yahoo serves only today's consensus; the free
sources keep no history). Roadmap step 5.

Per producer, from Yahoo's quoteSummary endpoint (unofficial, no key):
  earningsTrend       EPS and revenue estimates for the current and next quarter and year
                      (average, low, high, number of analysts, year-ago EPS, growth), the
                      EPS trend (today, 7, 30, 60 and 90 days ago) and revisions up/down
  financialData       price targets (mean, median, high, low), recommendation mean and key,
                      number of analyst opinions, current price, reporting currency
  recommendationTrend strong buy ... strong sell counts, this month and the last three
  calendarEvents      next earnings date(s) and the estimates Yahoo shows for it

Appends to data/raw/consensus/consensus_yahoo.csv, one row per value, only when the value
changed since its latest stored version (key: ticker, module, period, end_date, field);
"date" is the UTC date the value was first seen. So the file grows with revisions, not
with days, and the value on any past date is the latest version dated on or before it.

Yahoo needs a session cookie and a "crumb" token for this endpoint. The script gets both
the way a browser does (a request to fc.yahoo.com, then /v1/test/getcrumb). It accepts no
consent forms on your behalf: if Yahoo asks for consent (some EU connections), the run
fails with a clear message. The cookie and crumb are never printed or stored.

Usage (from the repo root):
  python3 scripts/fetch/fetch_consensus.py [--only NUE,STLD]

Exit code: 0 if every producer fetched, 2 if some failed, 3 if more than 30% failed or no
session could be opened. In scripts/refresh_daily.sh it is report only.
"""
import argparse
import datetime as dt
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (BACKOFF_SECONDS, CONSENSUS_COLUMNS, CONSENSUS_FILE, CONSENSUS_KEY, REPO, RETRIES,  # noqa: E402
                    TIMEOUT, _is_transient, append_rows, now_utc, too_many_failures, write_manifest)
from fetch_prices import EQUITIES  # noqa: E402

BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0 Safari/537.36")
COOKIE_URL = "https://fc.yahoo.com"
CRUMB_URLS = ["https://query1.finance.yahoo.com/v1/test/getcrumb",
              "https://query2.finance.yahoo.com/v1/test/getcrumb"]
SUMMARY_URL = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}?{query}"
MODULES = ["earningsTrend", "financialData", "recommendationTrend", "calendarEvents"]
PAUSE = 1.0

TREND_BLOCKS = ["earningsEstimate", "revenueEstimate", "epsTrend", "epsRevisions"]
FINANCIAL_FIELDS = ["currentPrice", "targetHighPrice", "targetLowPrice", "targetMeanPrice", "targetMedianPrice",
                    "recommendationMean", "numberOfAnalystOpinions"]
TEXT_FIELDS = ["recommendationKey", "financialCurrency"]          # stored as text
RECOMMENDATION_FIELDS = ["strongBuy", "buy", "hold", "sell", "strongSell"]
EARNINGS_FIELDS = ["earningsAverage", "earningsLow", "earningsHigh", "revenueAverage", "revenueLow",
                   "revenueHigh", "isEarningsDateEstimate"]


class Session:
    """Cookie jar plus crumb. Nothing here is printed or written to disk."""

    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.crumb = None

    def get(self, url, allow_404=False):
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "*/*"})
        for attempt in range(RETRIES + 1):
            try:
                with self.opener.open(req, timeout=TIMEOUT) as resp:
                    return resp.read(), resp.geturl()
            except urllib.error.HTTPError as exc:
                if allow_404 and exc.code == 404:
                    return b"", url                       # fc.yahoo.com answers 404 but sets the cookie
                if attempt == RETRIES or not _is_transient(exc):
                    raise
            except Exception as exc:  # noqa: BLE001
                if attempt == RETRIES or not _is_transient(exc):
                    raise
            time.sleep(BACKOFF_SECONDS * 2 ** attempt)

    def open(self):
        _, final = self.get(COOKIE_URL, allow_404=True)
        if "consent" in urllib.parse.urlparse(final).netloc:
            raise RuntimeError("Yahoo redirected to its consent page; no session cookie was set "
                               "(this script does not accept consent forms)")
        last = None
        for url in CRUMB_URLS:
            try:
                body, _ = self.get(url)
            except Exception as exc:  # noqa: BLE001
                last = f"{type(exc).__name__} {getattr(exc, 'code', '')}".strip()
                continue
            crumb = body.decode("utf-8", "replace").strip()
            if crumb and len(crumb) < 64 and "<" not in crumb and " " not in crumb:
                self.crumb = crumb
                return
            last = "unexpected crumb answer"
        raise RuntimeError(f"could not get a crumb from Yahoo ({last})")

    def summary(self, symbol):
        q = urllib.parse.urlencode({"modules": ",".join(MODULES), "crumb": self.crumb})
        body, _ = self.get(SUMMARY_URL.format(symbol=urllib.parse.quote(symbol), query=q))
        return json.loads(body)


def num(v):
    """Yahoo wraps numbers as {"raw": x, "fmt": "..."}; {} means missing."""
    if isinstance(v, dict):
        v = v.get("raw")
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)) and v == v:                    # drops NaN
        return v
    return None


def fmt(v):
    return repr(float(v)) if isinstance(v, float) else str(v)


def parse(symbol, payload, today):
    qs = payload.get("quoteSummary") or {}
    results = qs.get("result")
    if not results:
        err = qs.get("error") or {}
        raise ValueError(f"no result ({err.get('code', '')}: {err.get('description', '')})".strip())
    r = results[0]
    rows = []

    def add(module, period, end, field, value):
        rows.append({"date": today, "ticker": symbol, "module": module, "period": period, "end_date": end,
                     "field": field, "value": value})

    for tr in (r.get("earningsTrend") or {}).get("trend", []) or []:
        period, end = str(tr.get("period", "")), str(tr.get("endDate") or "")
        g = num(tr.get("growth"))
        if g is not None:
            add("earningsTrend", period, end, "growth", fmt(g))
        for blk in TREND_BLOCKS:
            for k, v in (tr.get(blk) or {}).items():
                x = num(v)
                if x is not None:
                    add("earningsTrend", period, end, f"{blk}.{k}", fmt(x))

    fd = r.get("financialData") or {}
    for k in FINANCIAL_FIELDS:
        x = num(fd.get(k))
        if x is not None:
            add("financialData", "", "", k, fmt(x))
    for k in TEXT_FIELDS:
        v = fd.get(k)
        if isinstance(v, str) and v and v.lower() != "none":
            add("financialData", "", "", k, v)

    for tr in (r.get("recommendationTrend") or {}).get("trend", []) or []:
        period = str(tr.get("period", ""))
        for k in RECOMMENDATION_FIELDS:
            x = num(tr.get(k))
            if x is not None:
                add("recommendationTrend", period, "", k, fmt(x))

    earn = (r.get("calendarEvents") or {}).get("earnings") or {}
    for i, d in enumerate(earn.get("earningsDate") or []):
        x = num(d)
        if x is not None:
            add("calendarEvents", "", "", f"earningsDate.{i}",
                dt.datetime.fromtimestamp(x, dt.timezone.utc).date().isoformat())
    for k in EARNINGS_FIELDS:
        x = num(earn.get(k))
        if x is not None:
            add("calendarEvents", "", "", k, fmt(x))
    return rows


def main():
    p = argparse.ArgumentParser(description="Append analyst consensus snapshots from Yahoo.")
    p.add_argument("--only", default="", help="comma-separated Yahoo symbols (default: all producers)")
    a = p.parse_args()
    symbols = [e[0] for e in EQUITIES]
    if a.only:
        wanted = [s.strip() for s in a.only.split(",") if s.strip()]
        unknown = sorted(set(wanted) - set(symbols))
        if unknown:
            print(f"unknown symbols in --only: {', '.join(unknown)}", file=sys.stderr)
            return 1
        symbols = [s for s in symbols if s in wanted]

    session = Session()
    try:
        session.open()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  Yahoo session: {exc}", file=sys.stderr)
        return 3

    retrieved_at = now_utc()
    today = retrieved_at[:10]
    all_rows, failures = [], []
    for sym in symbols:
        try:
            rows = parse(sym, session.summary(sym), today)
        except Exception as exc:  # noqa: BLE001
            # The URL holds the crumb, so only the error type and code are printed.
            print(f"FAIL  {sym:10s} {type(exc).__name__} {getattr(exc, 'code', '')} {exc if isinstance(exc, ValueError) else ''}".rstrip(),
                  file=sys.stderr)
            failures.append(sym)
            time.sleep(PAUSE)
            continue
        n_analysts = next((r["value"] for r in rows if r["field"] == "numberOfAnalystOpinions"), "-")
        periods = sorted({r["period"] for r in rows if r["module"] == "earningsTrend"})
        print(f"ok    {sym:10s} {len(rows):3d} values; analysts {n_analysts}; "
              f"estimate periods {', '.join(periods) or 'none'}")
        all_rows += rows
        time.sleep(PAUSE)

    n = append_rows(CONSENSUS_FILE, CONSENSUS_COLUMNS, CONSENSUS_KEY, all_rows, retrieved_at, ignore=("date",))
    print(f"appended {n} new or changed values to {CONSENSUS_FILE.relative_to(REPO)}")
    write_manifest()
    if too_many_failures(len(failures), len(symbols)):
        return 3
    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
