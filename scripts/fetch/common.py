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
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (steel-share-price/3.0)"
TIMEOUT = 40

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
MANIFEST = REPO / "data" / "MANIFEST.md"

PRICE_FILE = RAW / "prices" / "shares_daily.csv"
PRICE_COLUMNS = ["date", "ticker", "open", "high", "low", "close", "adj_close", "volume", "retrieved_at"]
PRICE_KEY = ["date", "ticker"]

INPUT_FILE = RAW / "inputs" / "inputs_daily.csv"
PRODUCT_FILE = RAW / "products" / "products_daily.csv"
SERIES_COLUMNS = ["date", "series", "value", "retrieved_at"]
SERIES_KEY = ["date", "series"]

# Shown in MANIFEST.md. Update when a source changes.
SOURCE_NOTES = {
    "prices/shares_daily.csv": "Yahoo Finance chart endpoint (unofficial, no key). Daily OHLC, adj_close and volume for 10 producers.",
    "inputs/inputs_daily.csv": "FRED CSV endpoint (no key) for PPI and gas/LNG/iron-ore series; Yahoo Finance futures for HRC, iron ore, TTF and Henry Hub; ENTSO-E Transparency Platform for DE-LU and FR day-ahead power (needs ENTSOE_TOKEN).",
    "products/products_daily.csv": "No free source configured yet. File holds the header only.",
}


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def now_utc():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def append_rows(path, columns, key, rows, retrieved_at):
    """
    Append rows that are new or changed since their latest stored version.

    rows: iterable of dicts that hold every column except retrieved_at.
    Returns the number of rows appended.
    """
    value_cols = [c for c in columns if c not in key and c != "retrieved_at"]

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
        if prev is not None and all(prev[c] == vals[c] for c in value_cols):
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
