#!/usr/bin/env python3
"""
Fetch the list of SEC filings (form, filing date, 8-K item numbers, acceptance time) for the
producers with source "edgar" in configs/fundamentals.yaml (NUE, STLD, CLF, MT), from the
EDGAR submissions API. Used to date earnings releases: a US company files its results
press release as an 8-K under Item 2.02 ("Results of Operations and Financial Condition"),
usually days or weeks before the 10-Q or 10-K that the fundamentals panel is dated by.
ArcelorMittal files its releases as 6-Ks, which carry no item numbers.

Keeps the forms in FORMS and appends new or changed rows to
data/raw/fundamentals/edgar_filings.csv (one row per filing, "date" = filing date,
key = ticker and accession number). Also writes, rebuilt each run:

  data/processed/fundamentals/edgar_filings_summary.csv   filings per company, form and year

The SEC asks automated clients to identify themselves: SEC_USER_AGENT in .env, as for
fetch_fundamentals_edgar.py.

Usage (from the repo root):
  python3 scripts/fetch/fetch_filings_edgar.py

Exit code: 0 if every company fetched, 1 on a setup error, 2 if some failed, 3 if more
than 30% failed.
"""
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (EDGAR_FILINGS_COLUMNS, EDGAR_FILINGS_FILE, EDGAR_FILINGS_KEY, REPO,  # noqa: E402
                    append_rows, http_get, now_utc, too_many_failures, write_manifest)
from fetch_fundamentals_edgar import lookup_ciks, write_csv  # noqa: E402

CONFIG = REPO / "configs" / "fundamentals.yaml"
OUT = REPO / "data" / "processed" / "fundamentals"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
PAGE_URL = "https://data.sec.gov/submissions/{name}"

# Results releases (8-K, 6-K) and the periodic reports they precede.
FORMS = {"8-K", "8-K/A", "6-K", "6-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A", "20-F", "20-F/A"}

# Columnar arrays in the API answer -> raw file columns
FIELDS = {"accessionNumber": "accn", "filingDate": "date", "form": "form", "items": "items",
          "reportDate": "report_date", "acceptanceDateTime": "acceptance_datetime",
          "primaryDocument": "primary_document", "primaryDocDescription": "primary_doc_description"}


def rows_from_block(block, ticker, cik):
    """One block of the submissions answer (filings.recent, or an older page) -> rows."""
    n = len(block.get("accessionNumber", []))
    for name in FIELDS:
        if name in block and len(block[name]) != n:
            raise ValueError(f"column {name} has {len(block[name])} entries, expected {n}")
    out = []
    for i in range(n):
        r = {"ticker": ticker, "cik": cik}
        for name, col in FIELDS.items():
            v = block.get(name, [""] * n)[i]
            r[col] = "" if v is None else str(v).strip()
        if r["form"] not in FORMS:
            continue
        out.append(r)
    return out


def fetch_company(ticker, cik, headers, pause):
    first = json.loads(http_get(SUBMISSIONS_URL.format(cik=cik), headers=headers))
    filings = first.get("filings", {})
    rows = rows_from_block(filings.get("recent", {}), ticker, cik)
    pages = [f["name"] for f in filings.get("files", []) if f.get("name")]
    for name in pages:
        time.sleep(pause)
        rows += rows_from_block(json.loads(http_get(PAGE_URL.format(name=name), headers=headers)), ticker, cik)
    # The same accession can appear on two pages; keep one
    seen, unique = set(), []
    for r in rows:
        if r["accn"] in seen:
            continue
        seen.add(r["accn"])
        unique.append(r)
    return unique, first.get("name", ""), len(pages)


def summary(rows):
    c = Counter((r["ticker"], r["form"], r["date"][:4]) for r in rows)
    items202 = Counter((r["ticker"], r["date"][:4]) for r in rows
                       if r["form"].startswith("8-K") and "2.02" in r["items"].split(","))
    out = []
    for (t, form, year), n in sorted(c.items()):
        out.append({"ticker": t, "form": form, "year": year, "filings": n,
                    "with_item_2_02": items202.get((t, year), 0) if form == "8-K" else ""})
    return out


def main():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    ua = os.environ.get(cfg["edgar"]["user_agent_env"], "").strip()
    if not ua or "@" not in ua:
        print(f"set {cfg['edgar']['user_agent_env']} in .env to a name and contact email "
              f"(the SEC requires it)", file=sys.stderr)
        return 1
    headers = {"User-Agent": ua, "Accept-Encoding": "identity"}
    pause = float(cfg["edgar"].get("pause_seconds", 0.3))
    producers = {t: p for t, p in cfg["producers"].items() if p["source"] == "edgar"}

    try:
        ciks = lookup_ciks(headers)
    except Exception as e:  # noqa: BLE001
        print(f"could not read the SEC ticker list: {type(e).__name__}: {e}", file=sys.stderr)
        return 3
    time.sleep(pause)

    retrieved_at = now_utc()
    all_rows, failures = [], []
    for ticker, p in producers.items():
        cik = ciks.get(p["sec_ticker"].upper())
        if cik is None:
            print(f"FAIL  {ticker}: {p['sec_ticker']} not in the SEC ticker list", file=sys.stderr)
            failures.append(ticker)
            continue
        try:
            rows, name, pages = fetch_company(ticker, cik, headers, pause)
        except Exception as e:  # noqa: BLE001
            print(f"FAIL  {ticker} (CIK {cik}): {type(e).__name__}: {e}", file=sys.stderr)
            failures.append(ticker)
            time.sleep(pause)
            continue
        forms = Counter(r["form"] for r in rows)
        n202 = sum(1 for r in rows if r["form"].startswith("8-K") and "2.02" in r["items"].split(","))
        first = min((r["date"] for r in rows), default="-")
        print(f"ok    {ticker} (CIK {cik}, {name}): {len(rows)} filings from {first} "
              f"({', '.join(f'{k} {v}' for k, v in sorted(forms.items()))}; "
              f"8-K with Item 2.02: {n202}; {pages} older page(s))")
        all_rows += rows
        time.sleep(pause)

    n = append_rows(EDGAR_FILINGS_FILE, EDGAR_FILINGS_COLUMNS, EDGAR_FILINGS_KEY, all_rows, retrieved_at)
    print(f"appended {n} new or changed rows to {EDGAR_FILINGS_FILE.relative_to(REPO)}")
    write_csv(OUT / "edgar_filings_summary.csv", summary(all_rows))
    print(f"wrote {(OUT / 'edgar_filings_summary.csv').relative_to(REPO)}")
    write_manifest()
    if too_many_failures(len(failures), len(producers)):
        return 3
    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
