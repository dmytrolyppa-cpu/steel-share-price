#!/usr/bin/env python3
"""
Fetch financial statement facts from Japan's EDINET (API v2) for the producers with source
"edinet" in configs/fundamentals.yaml (Nippon Steel, JFE Holdings).

1. Lists the documents filed on each day in the configured filing windows (or every day
   with --all-days), and keeps annual, quarterly and semi-annual reports (and amendments)
   of the configured companies. Day lists are cached in data/cache/edinet/lists/ (git-
   ignored); days in the last 10 days are fetched again. The API serves about the last ten
   years of lists (older dates answer 404), so the scan starts there.
2. Downloads each report's CSV version (type=5, a zip of UTF-16 tab-separated files) to
   data/cache/edinet/docs/ (git-ignored), once.
3. Keeps numeric facts of the configured taxonomies (and, with keep_filer_elements, the
   company's own extension elements, where Japanese IFRS filers put lines such as bonds and
   borrowings) in contexts for the report's own period
   (consolidated, no prior-year comparatives, no segment members) and appends new or changed
   ones to data/raw/fundamentals/edinet_facts.csv ("date" = submission date).

Also writes, rebuilt each run:
  data/processed/fundamentals/edinet_documents.csv  the reports found
  data/processed/fundamentals/edinet_elements.csv   every element kept, with its Japanese
                                                     name, how many reports carry it and an
                                                     example value (to map items)

Japan dropped quarterly reports from April 2024: for March year-end companies the last is
the October-December 2023 quarter, and a semi-annual report follows from April-September 2024.

Needs EDINET_API_KEY in .env (never printed; the key travels in the request URL, so URLs
are never printed either).

Usage (from the repo root):
  python3 scripts/fetch/fetch_fundamentals_edinet.py [--all-days] [--since YYYY-MM-DD]

Exit code: 0 if everything fetched, 1 on a setup error, 2 if some days or reports failed,
3 if more than 30% of the reports failed or no report was found.
"""
import argparse
import csv
import datetime as dt
import io
import json
import os
import sys
import time
import zipfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (EDINET_COLUMNS, EDINET_FILE, EDINET_KEY, REPO, append_rows, http_get,  # noqa: E402
                    now_utc, too_many_failures, write_manifest)

CONFIG = REPO / "configs" / "fundamentals.yaml"
OUT = REPO / "data" / "processed" / "fundamentals"
CACHE = REPO / "data" / "cache" / "edinet"
BASE = "https://api.edinet-fsa.go.jp/api/v2"
REFRESH_DAYS = 10
# The document-list API answers 404 for dates older than about ten years, so the scan
# starts at the oldest date it serves; older reports are out of reach through the API.
API_HISTORY_DAYS = 3650 - 7


class OutOfRange(Exception):
    """The API has no list for this date (404)."""


def days_to_scan(cfg, all_days, since, today):
    start = max(dt.date(int(cfg["edinet"]["start_year"]), 1, 1), today - dt.timedelta(days=API_HISTORY_DAYS))
    if since:
        start = max(start, dt.date.fromisoformat(since))
    days = []
    d = start
    while d <= today:
        if all_days:
            days.append(d)
        else:
            md = d.strftime("%m-%d")
            if any(a <= md <= b for a, b in cfg["edinet"]["windows"]):
                days.append(d)
        d += dt.timedelta(days=1)
    return days


def day_list(day, key, today, pause):
    """The day's document list (cached). Returns (results, fetched_now)."""
    path = CACHE / "lists" / f"{day.isoformat()}.json"
    if path.exists() and (today - day).days > REFRESH_DAYS:
        return json.loads(path.read_text(encoding="utf-8")), False
    raw = http_get(f"{BASE}/documents.json?date={day.isoformat()}&type=2&Subscription-Key={key}")
    data = json.loads(raw)
    status = str((data.get("metadata") or {}).get("status", data.get("StatusCode", "")))
    if status == "404":
        raise OutOfRange()
    if status != "200":
        msg = (data.get("metadata") or {}).get("message") or data.get("message") or ""
        raise RuntimeError(f"EDINET status {status}: {msg}")
    results = data.get("results") or []
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    time.sleep(pause)
    return results, True


def doc_zip(doc_id, key, pause):
    path = CACHE / "docs" / f"{doc_id}.zip"
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes()
    data = http_get(f"{BASE}/documents/{doc_id}?type=5&Subscription-Key={key}")
    if not data.startswith(b"PK"):
        try:
            info = json.loads(data)
            msg = (info.get("metadata") or {}).get("message") or info.get("message") or ""
        except Exception:  # noqa: BLE001
            msg = data[:80].decode("utf-8", "replace")
        raise RuntimeError(f"not a zip: {msg}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    time.sleep(pause)
    return data


def read_csvs(blob):
    """Yield the rows of every XBRL-to-CSV file in the zip, except the audit reports."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in z.namelist():
            base = name.rsplit("/", 1)[-1]
            if not base.lower().endswith(".csv") or base.startswith("jpaud"):
                continue
            raw = z.read(name)
            text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
            reader = csv.reader(io.StringIO(text), delimiter="\t")
            header = next(reader, None)
            if not header or len(header) < 9:
                continue
            yield from reader


def to_number(v):
    v = (v or "").strip().replace(",", "")
    if v in ("", "-", "－", "―", "△"):
        return None
    if v.startswith("△"):          # Japanese minus sign in some presentations
        v = "-" + v[1:]
    try:
        float(v)
    except ValueError:
        return None
    return v


def facts_from_doc(blob, meta, ticker, cfg):
    prefixes = set(cfg["edinet"]["element_prefixes"])
    contexts = set(cfg["edinet"]["contexts"])
    filer = bool(cfg["edinet"].get("keep_filer_elements", False))
    rows, seen = [], set()
    for r in read_csvs(blob):
        if len(r) < 9:
            continue
        element, item, context, _rel, _cons, _ptype, unit_id, _unit, value = r[:9]
        prefix = element.split(":", 1)[0]
        is_filer = "_E" in prefix            # a company's own elements, e.g. jpcrp030000-asr_E01225-000
        if (prefix not in prefixes and not (filer and is_filer)) or context not in contexts:
            continue
        if element.endswith("TextBlock") or element.endswith("Abstract"):
            continue
        num = to_number(value)
        if num is None:
            continue
        k = (element, context, unit_id)
        if k in seen:
            continue
        seen.add(k)
        rows.append({"date": meta["submitDateTime"][:10], "ticker": ticker, "doc_id": meta["docID"],
                     "doc_type": cfg["edinet"]["doc_types"][meta["docTypeCode"]],
                     "doc_type_code": meta["docTypeCode"], "period_start": meta.get("periodStart") or "",
                     "period_end": meta.get("periodEnd") or "", "submit_datetime": meta["submitDateTime"],
                     "element": element, "context": context, "unit": unit_id, "value": num, "item_name": item})
    return rows


def write_csv(path, rows, fields=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fields or (list(rows[0]) if rows else [])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all-days", action="store_true", help="scan every day, not only the filing windows")
    ap.add_argument("--since", default="", help="first day to scan, YYYY-MM-DD")
    a = ap.parse_args()
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    key = os.environ.get(cfg["edinet"]["key_env"], "").strip()
    if not key:
        print(f"set {cfg['edinet']['key_env']} in .env (free key from the EDINET API site)", file=sys.stderr)
        return 1
    pause = float(cfg["edinet"].get("pause_seconds", 0.5))
    codes = {str(p["sec_code"]): t for t, p in cfg["producers"].items() if p["source"] == "edinet"}
    doc_types = set(cfg["edinet"]["doc_types"])
    today = dt.date.today()

    days = days_to_scan(cfg, a.all_days, a.since, today)
    found, day_fail, fetched, out_of_range = {}, [], 0, []
    print(f"scanning {len(days)} days of EDINET filings ({days[0]} to {days[-1]})" if days else "no days to scan")
    for i, day in enumerate(days, 1):
        try:
            results, now = day_list(day, key, today, pause)
            fetched += now
        except OutOfRange:
            out_of_range.append(day.isoformat())
            continue
        except Exception as e:  # noqa: BLE001
            day_fail.append(day.isoformat())
            print(f"FAIL  list {day}: {type(e).__name__}: {e}", file=sys.stderr)
            if len(day_fail) == 3 and i == 3:
                print("the first three days all failed: check EDINET_API_KEY and the connection", file=sys.stderr)
                return 3
            continue
        for m in results:
            if str(m.get("secCode") or "") in codes and str(m.get("docTypeCode") or "") in doc_types \
                    and str(m.get("csvFlag") or "") == "1" and m.get("docID"):
                found[m["docID"]] = m
        if i % 100 == 0:
            print(f"  {i} of {len(days)} days, {fetched} fetched now, {len(found)} reports found")

    retrieved_at = now_utc()
    rows, docs, doc_fail = [], [], []
    for doc_id, m in sorted(found.items(), key=lambda kv: kv[1]["submitDateTime"]):
        ticker = codes[str(m["secCode"])]
        try:
            blob = doc_zip(doc_id, key, pause)
            r = facts_from_doc(blob, m, ticker, cfg)
        except Exception as e:  # noqa: BLE001
            doc_fail.append(doc_id)
            print(f"FAIL  {ticker} {doc_id} {m.get('docDescription', '')}: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        rows += r
        docs.append({"ticker": ticker, "doc_id": doc_id, "doc_type": cfg["edinet"]["doc_types"][m["docTypeCode"]],
                     "period_start": m.get("periodStart"), "period_end": m.get("periodEnd"),
                     "submit_datetime": m["submitDateTime"], "facts_kept": len(r),
                     "description": m.get("docDescription", "")})
        print(f"ok    {ticker} {m['submitDateTime'][:10]} {docs[-1]['doc_type']:<18} "
              f"{m.get('periodStart')}..{m.get('periodEnd')}: {len(r)} facts")

    n = append_rows(EDINET_FILE, EDINET_COLUMNS, EDINET_KEY, rows, retrieved_at)
    print(f"appended {n} new or changed rows to {EDINET_FILE.relative_to(REPO)}")

    write_csv(OUT / "edinet_documents.csv", docs,
              ["ticker", "doc_id", "doc_type", "period_start", "period_end", "submit_datetime", "facts_kept", "description"])
    inv = {}
    for r in rows:
        k = (r["ticker"], r["element"], r["context"], r["unit"])
        e = inv.setdefault(k, {"ticker": r["ticker"], "element": r["element"], "item_name": r["item_name"],
                               "context": r["context"], "unit": r["unit"], "reports": 0, "doc_types": set(),
                               "first_period_end": r["period_end"], "last_period_end": r["period_end"],
                               "last_value": r["value"]})
        e["reports"] += 1
        e["doc_types"].add(r["doc_type"])
        if r["period_end"] < e["first_period_end"]:
            e["first_period_end"] = r["period_end"]
        if r["period_end"] >= e["last_period_end"]:
            e["last_period_end"], e["last_value"] = r["period_end"], r["value"]
    inv_rows = [{**e, "doc_types": ",".join(sorted(e["doc_types"]))} for e in inv.values()]
    inv_rows.sort(key=lambda e: (e["ticker"], -e["reports"], e["element"], e["context"]))
    write_csv(OUT / "edinet_elements.csv", inv_rows,
              ["ticker", "element", "item_name", "context", "unit", "reports", "doc_types",
               "first_period_end", "last_period_end", "last_value"])
    print(f"wrote {(OUT / 'edinet_documents.csv').relative_to(REPO)} ({len(docs)} reports) and edinet_elements.csv")
    write_manifest()

    if out_of_range:
        print(f"{len(out_of_range)} day(s) outside the API's history (404), skipped: "
              f"{out_of_range[0]} to {out_of_range[-1]}")
    if day_fail:
        print(f"{len(day_fail)} day list(s) failed: {', '.join(day_fail[:10])}" + (" ..." if len(day_fail) > 10 else ""),
              file=sys.stderr)
    if not found or too_many_failures(len(doc_fail), len(found)):
        return 3
    return 2 if (doc_fail or day_fail) else 0


if __name__ == "__main__":
    sys.exit(main())
