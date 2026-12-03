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
--diagnose prints what the session steps return (status codes, redirect host and path,
cookie names; never values) and saves nothing.

Second source: Alpha Vantage (free key ALPHAVANTAGE_API_KEY, shared with the price
cross-check; 25 requests a day, 5 a minute), for the four US-listed tickers mapped in
fetch_crosscheck_alphavantage.py: EARNINGS_ESTIMATES (EPS and revenue estimates by period,
with their earlier values and revisions) and the analyst fields of OVERVIEW (target price,
rating counts). Eight requests a day, to data/raw/consensus/consensus_alphavantage.csv,
same layout and rules. Every numeric field Alpha Vantage returns is kept, under its own name.

Usage (from the repo root):
  python3 scripts/fetch/fetch_consensus.py [--source all|yahoo|alphavantage] [--only NUE,STLD]
  python3 scripts/fetch/fetch_consensus.py --diagnose

Exit code: 0 if every request worked, 2 if some failed, 3 if more than 30% failed. In
scripts/refresh_daily.sh it is report only.
"""
import os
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
from common import (BACKOFF_SECONDS, CONSENSUS_AV_FILE, CONSENSUS_COLUMNS, CONSENSUS_FILE, CONSENSUS_KEY,  # noqa: E402
                    REPO, RETRIES, TIMEOUT, _is_transient, append_rows, http_get, now_utc, too_many_failures,
                    write_manifest)
from fetch_crosscheck_alphavantage import AV_SYMBOLS, CALL_GAP_SECONDS  # noqa: E402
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

    def get(self, url, allow_404=False, retry=True):
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "*/*"})
        for attempt in range(RETRIES + 1 if retry else 1):
            try:
                with self.opener.open(req, timeout=TIMEOUT) as resp:
                    return resp.read(), resp.geturl()
            except urllib.error.HTTPError as exc:
                if allow_404 and exc.code == 404:
                    return b"", url                       # fc.yahoo.com answers 404 but sets the cookie
                if not retry or attempt == RETRIES or not _is_transient(exc):
                    raise
            except Exception as exc:  # noqa: BLE001
                if not retry or attempt == RETRIES or not _is_transient(exc):
                    raise
            time.sleep(BACKOFF_SECONDS * 2 ** attempt)

    def cookie_names(self):
        jar = [h for h in self.opener.handlers if isinstance(h, urllib.request.HTTPCookieProcessor)][0].cookiejar
        return sorted({f"{c.name}@{c.domain}" for c in jar})

    def open(self):
        _, final = self.get(COOKIE_URL, allow_404=True)
        u = urllib.parse.urlparse(final)
        if "consent" in (u.netloc + u.path) or "guce" in u.netloc:
            raise RuntimeError(f"Yahoo redirected to its consent page ({u.netloc}{u.path}); no session cookie "
                               "was set (this script does not accept consent forms)")
        last = None
        for url in CRUMB_URLS:
            try:
                body, _ = self.get(url, retry=False)      # a refused crumb is not worth retrying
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


def diagnose():
    """Print what each session step returns: status, redirect host and path, cookie names. No values."""
    s = Session()
    for label, url, allow in [("cookie", COOKIE_URL, True)] + [("crumb", u, False) for u in CRUMB_URLS]:
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "*/*"})
        try:
            with s.opener.open(req, timeout=TIMEOUT) as resp:
                body, final, status = resp.read(), resp.geturl(), resp.status
        except urllib.error.HTTPError as exc:
            body, final, status = exc.read() if hasattr(exc, "read") else b"", exc.geturl() or url, exc.code
        except Exception as exc:  # noqa: BLE001
            print(f"{label:6s} {urllib.parse.urlparse(url).netloc}: {type(exc).__name__}")
            continue
        u = urllib.parse.urlparse(final)
        kind = "html" if body.lstrip()[:1] == b"<" else ("empty" if not body.strip() else f"text, {len(body)} bytes")
        print(f"{label:6s} {urllib.parse.urlparse(url).netloc}: HTTP {status}, ended at {u.netloc}{u.path}, body {kind}")
        print(f"       cookies so far: {', '.join(s.cookie_names()) or 'none'}")
    return 0


def run_yahoo(symbols, today):
    """-> rows, failed symbols"""
    session = Session()
    try:
        session.open()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  Yahoo session: {exc} (run with --diagnose for details)", file=sys.stderr)
        return [], list(symbols)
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
    return all_rows, failures


def av_query(function, symbol, key):
    q = urllib.parse.urlencode({"function": function, "symbol": symbol, "apikey": key})
    data = json.loads(http_get(f"https://www.alphavantage.co/query?{q}"))
    if "Error Message" in data:
        raise ValueError(f"{function} rejected: {str(data['Error Message'])[:120]}")
    notice = data.get("Note") or data.get("Information")
    if notice:
        raise ValueError(f"{function}: {str(notice)[:160]}")     # rate limit, key or premium notice
    return data


def av_number(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def parse_av_estimates(ticker, data, today):
    lists = [v for v in data.values() if isinstance(v, list)]
    if not lists:
        raise ValueError(f"EARNINGS_ESTIMATES: no list in the answer (keys: {', '.join(sorted(data))[:120]})")
    rows = []
    for item in lists[0]:
        if not isinstance(item, dict):
            continue
        end = str(item.get("date") or item.get("fiscalDateEnding") or "")
        period = str(item.get("horizon") or "")
        for k, v in item.items():
            if k in ("date", "fiscalDateEnding", "horizon"):
                continue
            x = av_number(v)
            if x is not None:
                rows.append({"date": today, "ticker": ticker, "module": "earningsEstimates", "period": period,
                             "end_date": end, "field": k, "value": fmt(x)})
    return rows


def parse_av_overview(ticker, data, today):
    rows = []
    for k, v in data.items():
        if k.startswith("Analyst"):
            x = av_number(v)
            if x is not None:
                rows.append({"date": today, "ticker": ticker, "module": "overview", "period": "", "end_date": "",
                             "field": k, "value": fmt(x)})
    return rows


def run_alphavantage(tickers, today):
    """-> rows, failed requests (ticker/function)"""
    key = os.environ.get("ALPHAVANTAGE_API_KEY", "")
    pairs = [(t, AV_SYMBOLS[t]) for t in tickers if t in AV_SYMBOLS]
    if not key:
        print("FAIL  Alpha Vantage: ALPHAVANTAGE_API_KEY not set", file=sys.stderr)
        return [], [f"{t}/all" for t, _ in pairs]
    rows, failures, first = [], [], True
    for t, sym in pairs:
        got = {}
        for function, parser in (("EARNINGS_ESTIMATES", parse_av_estimates), ("OVERVIEW", parse_av_overview)):
            if not first:
                time.sleep(CALL_GAP_SECONDS)
            first = False
            try:
                r = parser(t, av_query(function, sym, key), today)
                rows += r
                got[function] = len(r)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{t}/{function}")
                print(f"FAIL  {t:10s} AV {function}: {type(exc).__name__}: {exc}", file=sys.stderr)
        if got:
            periods = sorted({r["period"] for r in rows if r["ticker"] == t and r["module"] == "earningsEstimates"})
            print(f"ok    {t:10s} AV {', '.join(f'{k} {v}' for k, v in got.items())} values; "
                  f"periods {', '.join(periods) or 'none'}")
    return rows, failures


def main():
    p = argparse.ArgumentParser(description="Append analyst consensus snapshots (Yahoo, Alpha Vantage).")
    p.add_argument("--source", default="all", choices=["all", "yahoo", "alphavantage"])
    p.add_argument("--only", default="", help="comma-separated Yahoo symbols (default: all producers)")
    p.add_argument("--diagnose", action="store_true", help="show the Yahoo session steps and save nothing")
    a = p.parse_args()
    if a.diagnose:
        return diagnose()
    symbols = [e[0] for e in EQUITIES]
    if a.only:
        wanted = [s.strip() for s in a.only.split(",") if s.strip()]
        unknown = sorted(set(wanted) - set(symbols))
        if unknown:
            print(f"unknown symbols in --only: {', '.join(unknown)}", file=sys.stderr)
            return 1
        symbols = [s for s in symbols if s in wanted]

    retrieved_at = now_utc()
    today = retrieved_at[:10]
    failures, attempts = [], 0
    if a.source in ("all", "yahoo"):
        rows, failed = run_yahoo(symbols, today)
        attempts += len(symbols)
        failures += [f"yahoo/{s}" for s in failed]
        n = append_rows(CONSENSUS_FILE, CONSENSUS_COLUMNS, CONSENSUS_KEY, rows, retrieved_at, ignore=("date",)) if rows else 0
        print(f"Yahoo: appended {n} new or changed values to {CONSENSUS_FILE.relative_to(REPO)}")
    if a.source in ("all", "alphavantage"):
        rows, failed = run_alphavantage(symbols, today)
        attempts += 2 * sum(1 for s in symbols if s in AV_SYMBOLS)
        failures += [f"av/{s}" for s in failed]
        n = append_rows(CONSENSUS_AV_FILE, CONSENSUS_COLUMNS, CONSENSUS_KEY, rows, retrieved_at, ignore=("date",)) if rows else 0
        print(f"Alpha Vantage: appended {n} new or changed values to {CONSENSUS_AV_FILE.relative_to(REPO)}")
    write_manifest()
    if too_many_failures(len(failures), attempts):
        return 3
    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
