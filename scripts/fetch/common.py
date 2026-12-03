"""
Shared helpers for the fetch scripts.

Raw files are append-only. append_rows() adds a row only when its key is new or
its values differ from the latest stored version. Every appended row carries the
retrieved_at time, so a restated value (for example a new adj_close after a
dividend) is stored as a new version rather than overwriting the old one. Readers
take the latest retrieved_at per key.

Standard library only.
"""
import csv
import datetime as dt
import hashlib
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (steel-share-price/3.0)"
TIMEOUT = 40

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
MANIFEST = REPO / "data" / "MANIFEST.md"
ENV_FILE = REPO / ".env"


def load_env_file(path=ENV_FILE):
    """
    Read KEY=VALUE lines from the git-ignored .env file into os.environ.
    A variable that is already set in the environment keeps its value.
    Values are never printed.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


load_env_file()

PRICE_FILE = RAW / "prices" / "shares_daily.csv"
PRICE_COLUMNS = ["date", "ticker", "open", "high", "low", "close", "adj_close", "volume", "retrieved_at"]
PRICE_KEY = ["date", "ticker"]

INPUT_FILE = RAW / "inputs" / "inputs_daily.csv"
PRODUCT_FILE = RAW / "products" / "products_daily.csv"
SERIES_COLUMNS = ["date", "series", "value", "retrieved_at"]
SERIES_KEY = ["date", "series"]

# Control variables: exchange rates and regional equity indices. Same layout as inputs.
FACTOR_FILE = RAW / "factors" / "factors_daily.csv"

# Cross-check: recent unadjusted closes from Alpha Vantage. No adj_close.
CROSSCHECK_FILE = RAW / "prices" / "crosscheck_alphavantage_daily.csv"
CROSSCHECK_COLUMNS = ["date", "ticker", "open", "high", "low", "close", "volume", "retrieved_at"]
CROSSCHECK_KEY = ["date", "ticker"]

# Company financial statements: one row per fact and filing, dated by the filing date
# ("date"), so a panel can use only what was public at each date. See configs/fundamentals.yaml.
EDGAR_FILE = RAW / "fundamentals" / "edgar_facts.csv"
EDGAR_COLUMNS = ["date", "ticker", "cik", "taxonomy", "concept", "unit", "start", "end", "value",
                 "accn", "form", "fy", "fp", "frame", "retrieved_at"]
EDGAR_KEY = ["ticker", "taxonomy", "concept", "unit", "start", "end", "accn"]
# Filing list (form, filing date, 8-K items, acceptance time): dates earnings releases.
EDGAR_FILINGS_FILE = RAW / "fundamentals" / "edgar_filings.csv"
EDGAR_FILINGS_COLUMNS = ["date", "ticker", "cik", "accn", "form", "items", "report_date", "acceptance_datetime",
                         "primary_document", "primary_doc_description", "retrieved_at"]
EDGAR_FILINGS_KEY = ["ticker", "accn"]
EDINET_FILE = RAW / "fundamentals" / "edinet_facts.csv"
# Analyst consensus snapshots (Yahoo): a row is stored when a value changes; "date" is the
# UTC date it was first seen with that value.
CONSENSUS_FILE = RAW / "consensus" / "consensus_yahoo.csv"
CONSENSUS_AV_FILE = RAW / "consensus" / "consensus_alphavantage.csv"   # same layout
CONSENSUS_COLUMNS = ["date", "ticker", "module", "period", "end_date", "field", "value", "retrieved_at"]
CONSENSUS_KEY = ["ticker", "module", "period", "end_date", "field"]
EDINET_COLUMNS = ["date", "ticker", "doc_id", "doc_type", "doc_type_code", "period_start", "period_end",
                  "submit_datetime", "element", "context", "unit", "value", "item_name", "retrieved_at"]
EDINET_KEY = ["ticker", "doc_id", "element", "context", "unit"]

# Shown in MANIFEST.md. Update when a source changes.
SOURCE_NOTES = {
    "prices/shares_daily.csv": "Yahoo Finance chart endpoint (unofficial, no key). Daily OHLC, adj_close and volume for 10 producers.",
    "inputs/inputs_daily.csv": "FRED CSV endpoint (no key) for steel and scrap PPIs, gas/LNG/iron-ore series and Brent/WTI spot oil; Yahoo Finance futures for HRC, iron ore, TTF and Henry Hub (and HMS scrap CFR Turkey, latest day only), and adjusted closes for Warrior Met Coal (HCC, coking-coal proxy), Sims Ltd (SGM.AX, scrap proxy, dated in Sydney time) and the BDRY freight ETF; Sina Finance for Chinese futures, main contract close and open interest: Dalian coking coal, coke and iron ore, Shanghai hot-rolled coil and rebar; FRED for US iron and steel capacity utilisation and industrial production (Fed G.17); ENTSO-E Transparency Platform for DE-LU and FR day-ahead power (needs ENTSOE_TOKEN).",
    "products/products_daily.csv": "No free source configured yet. File holds the header only.",
    "factors/factors_daily.csv": "FX: Fed H.10 noon NY rates via FRED CSV endpoint (no key; published weekly), plus Yahoo Finance FX as a cross-check. Indices: Yahoo Finance (S&P 500, STOXX 600, EURO STOXX 50, Nikkei 225, KOSPI). Yahoo bars dated in the exchange time zone.",
    "fundamentals/edgar_facts.csv": "SEC EDGAR XBRL company facts API (no key; needs SEC_USER_AGENT with a contact). Selected us-gaap, ifrs-full and dei facts for NUE, STLD, CLF and MT as filed in 10-K, 10-Q, 20-F and 6-K reports; date = filing date.",
    "fundamentals/edgar_filings.csv": "SEC EDGAR submissions API (no key; needs SEC_USER_AGENT). Filing list for NUE, STLD, CLF and MT: 8-K (with item numbers; Item 2.02 = results release), 6-K, 10-Q, 10-K and 20-F, with filing date and acceptance time; date = filing date.",
    "fundamentals/edinet_facts.csv": "Japan FSA EDINET API v2 (needs EDINET_API_KEY). Numeric consolidated facts for the report's own period from the CSV version of annual, quarterly and semi-annual reports of Nippon Steel and JFE; date = submission date.",
    "consensus/consensus_yahoo.csv": "Yahoo Finance quoteSummary (unofficial; session cookie and crumb, no key). Analyst consensus for the 10 producers: EPS and revenue estimates by period, EPS trend and revisions, price targets and recommendations, next earnings date. Stored when a value changes; date = first day seen.",
    "consensus/consensus_alphavantage.csv": "Alpha Vantage EARNINGS_ESTIMATES and the analyst fields of OVERVIEW (free key, needs ALPHAVANTAGE_API_KEY) for NUE, STLD, CLF and MT. Same layout as the Yahoo file; stored when a value changes.",
    "prices/crosscheck_alphavantage_daily.csv": "Alpha Vantage TIME_SERIES_DAILY (free key, needs ALPHAVANTAGE_API_KEY). Last 100 trading days, unadjusted closes. Cross-check only; no adj_close.",
}


RETRIES = 3           # extra attempts after the first, for transient errors only
BACKOFF_SECONDS = 2   # waits 2s, 4s, 8s between attempts

# A run where more than 30% of a source's series fail is treated as failed.
MIN_SUCCESS_SHARE = 0.7


def _is_transient(exc):
    """Rate limits (429), server errors (5xx) and network errors are retried. Other 4xx are not."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or exc.code >= 500
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError))


def http_get(url, headers=None):
    """GET with retries. headers replaces the default User-Agent (the SEC needs its own)."""
    if headers is None:
        headers = {} if "stlouisfed.org" in url else {"User-Agent": UA}
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read()
        except Exception as exc:
            if attempt == RETRIES or not _is_transient(exc):
                raise
            wait = BACKOFF_SECONDS * 2 ** attempt
            print(f"  retry {attempt + 1}/{RETRIES} in {wait}s after {type(exc).__name__}: {exc}", file=sys.stderr)
            time.sleep(wait)


def too_many_failures(failed, total):
    """True when so many series failed that the run should count as failed."""
    return total > 0 and failed / total > 1 - MIN_SUCCESS_SHARE


def now_utc():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def append_rows(path, columns, key, rows, retrieved_at, ignore=()):
    """
    Append rows that are new or changed since their latest stored version.

    rows: iterable of dicts that hold every column except retrieved_at.
    ignore: columns stored but not compared (for example the snapshot date of a value that
    is saved only when it changes).
    Returns the number of rows appended.
    """
    value_cols = [c for c in columns if c not in key and c != "retrieved_at"]
    compare_cols = [c for c in value_cols if c not in ignore]

    latest = {}
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                k = tuple(r[c] for c in key)
                prev = latest.get(k)
                if prev is None or r["retrieved_at"] >= prev["retrieved_at"]:
                    latest[k] = r

    to_write = []
    for r in rows:
        k = tuple(str(r[c]) for c in key)
        vals = {c: ("" if r.get(c) is None else str(r[c])) for c in value_cols}
        prev = latest.get(k)
        if prev is not None and all(prev[c] == vals[c] for c in compare_cols):
            continue
        out = {**vals, **{c: str(r[c]) for c in key}, "retrieved_at": retrieved_at}
        to_write.append(out)
        latest[k] = out

    new_file = not path.exists()
    if not to_write and not new_file:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        if new_file:
            w.writeheader()
        w.writerows(to_write)
    return len(to_write)


def _file_stats(path, key_col):
    """Per-key row counts and date ranges, plus file-level totals."""
    if not path.exists():
        return None
    per_key, dates, last_retrieved, rows = {}, [], "", 0
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows += 1
            d = r["date"]
            dates.append(d)
            last_retrieved = max(last_retrieved, r["retrieved_at"])
            info = per_key.setdefault(r[key_col], {"rows": 0, "first": d, "last": d})
            info["rows"] += 1
            info["first"] = min(info["first"], d)
            info["last"] = max(info["last"], d)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "rows": rows,
        "first": min(dates) if dates else "",
        "last": max(dates) if dates else "",
        "last_retrieved": last_retrieved,
        "sha256": sha,
        "per_key": per_key,
    }


def write_manifest():
    """Regenerate data/MANIFEST.md from the raw files on disk."""
    files = [
        ("prices/shares_daily.csv", PRICE_FILE, "ticker"),
        ("inputs/inputs_daily.csv", INPUT_FILE, "series"),
        ("products/products_daily.csv", PRODUCT_FILE, "series"),
        ("factors/factors_daily.csv", FACTOR_FILE, "series"),
        ("prices/crosscheck_alphavantage_daily.csv", CROSSCHECK_FILE, "ticker"),
        ("fundamentals/edgar_facts.csv", EDGAR_FILE, "ticker"),
        ("fundamentals/edgar_filings.csv", EDGAR_FILINGS_FILE, "ticker"),
        ("fundamentals/edinet_facts.csv", EDINET_FILE, "ticker"),
        ("consensus/consensus_yahoo.csv", CONSENSUS_FILE, "ticker"),
        ("consensus/consensus_alphavantage.csv", CONSENSUS_AV_FILE, "ticker"),
    ]
    out = [
        "# Data manifest",
        "",
        f"Generated {now_utc()} by `scripts/fetch/`. Do not edit by hand.",
        "",
        "## Files",
        "",
        "| File | Rows | Date range | Last retrieved (UTC) | SHA-256 |",
        "|---|---|---|---|---|",
    ]
    details = []
    for rel, path, key_col in files:
        st = _file_stats(path, key_col)
        if st is None:
            out.append(f"| {rel} | not created | | | |")
            continue
        out.append(f"| {rel} | {st['rows']} | {st['first']} to {st['last']} | "
                   f"{st['last_retrieved'] or '-'} | `{st['sha256'][:16]}...` |")
        details.append((rel, key_col, st))

    out += ["", "## Sources", ""]
    for rel, desc in SOURCE_NOTES.items():
        out.append(f"- **{rel}**: {desc}")

    for rel, key_col, st in details:
        if not st["per_key"]:
            continue
        out += ["", f"## Coverage: {rel}", "", f"| {key_col} | Rows | First | Last |", "|---|---|---|---|"]
        for k in sorted(st["per_key"]):
            i = st["per_key"][k]
            out.append(f"| {k} | {i['rows']} | {i['first']} | {i['last']} |")

    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text("\n".join(out) + "\n", encoding="utf-8")
