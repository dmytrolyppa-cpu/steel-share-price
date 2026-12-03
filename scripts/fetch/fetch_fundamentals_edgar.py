#!/usr/bin/env python3
"""
Fetch company financial statement facts from SEC EDGAR (XBRL company facts API) for the
producers with source "edgar" in configs/fundamentals.yaml (NUE, STLD, CLF, MT).

Keeps the concepts listed in the config, every period and every filing that reported
them, and appends new or changed facts to data/raw/fundamentals/edgar_facts.csv (one row
per fact and filing, "date" = filing date). Also writes, rebuilt each run:

  data/processed/fundamentals/edgar_concepts.csv   every concept each company reports
                                                    (to extend the config)
  data/processed/fundamentals/edgar_coverage.csv   per company and canonical item: which
                                                    candidate concepts it uses, periods, years

The SEC asks automated clients to identify themselves: set SEC_USER_AGENT in .env, e.g.
  SEC_USER_AGENT=Your Name you@example.com

Usage (from the repo root):
  python3 scripts/fetch/fetch_fundamentals_edgar.py

Exit code: 0 if every company fetched, 1 on a setup error, 2 if some failed, 3 if more
than 30% failed.
"""
import json
import os
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (EDGAR_COLUMNS, EDGAR_FILE, EDGAR_KEY, REPO, append_rows, http_get,  # noqa: E402
                    now_utc, too_many_failures, write_manifest)

CONFIG = REPO / "configs" / "fundamentals.yaml"
OUT = REPO / "data" / "processed" / "fundamentals"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"


def lookup_ciks(headers):
    data = json.loads(http_get(TICKERS_URL, headers=headers))
    return {str(v["ticker"]).upper(): int(v["cik_str"]) for v in data.values()}


def wanted_concepts(cfg):
    """{taxonomy: {concept: canonical item}}"""
    out = {}
    for tax, items in cfg["edgar"]["concepts"].items():
        for item, cands in items.items():
            for c in cands:
                out.setdefault(tax, {})[c] = item
    return out


def extract(ticker, cik, facts, wanted):
    rows, seen, conflicts = [], {}, 0
    for tax, concepts in facts.get("facts", {}).items():
        for concept, body in concepts.items():
            if concept not in wanted.get(tax, {}):
                continue
            for unit, items in body.get("units", {}).items():
                for f in items:
                    r = {"date": f.get("filed", ""), "ticker": ticker, "cik": cik, "taxonomy": tax,
                         "concept": concept, "unit": unit, "start": f.get("start", ""), "end": f.get("end", ""),
                         "value": f.get("val"), "accn": f.get("accn", ""), "form": f.get("form", ""),
                         "fy": f.get("fy", ""), "fp": f.get("fp", ""), "frame": f.get("frame", "")}
                    k = tuple(str(r[c]) for c in EDGAR_KEY)
                    if k in seen:
                        if str(seen[k]["value"]) != str(r["value"]):
                            conflicts += 1          # same filing, period and concept, two values: keep the first
                        continue
                    seen[k] = r
                    rows.append(r)
    return rows, conflicts


def inventory(ticker, facts):
    rows = []
    for tax, concepts in facts.get("facts", {}).items():
        for concept, body in concepts.items():
            items = [f for u in body.get("units", {}).values() for f in u]
            ends = sorted(f.get("end", "") for f in items if f.get("end"))
            rows.append({"ticker": ticker, "taxonomy": tax, "concept": concept, "label": body.get("label", ""),
                         "units": ",".join(sorted(body.get("units", {}))), "facts": len(items),
                         "first_end": ends[0] if ends else "", "last_end": ends[-1] if ends else "",
                         "forms": ",".join(sorted({f.get("form", "") for f in items}))})
    return rows


def coverage(ticker, rows, cfg):
    out = []
    for tax, items in cfg["edgar"]["concepts"].items():
        for item, cands in items.items():
            for c in cands:
                rr = [r for r in rows if r["taxonomy"] == tax and r["concept"] == c]
                if not rr:
                    continue
                ends = sorted(r["end"] for r in rr)
                out.append({"ticker": ticker, "item": item, "taxonomy": tax, "concept": c,
                            "preference": cands.index(c) + 1, "facts": len(rr),
                            "periods": len({(r["start"], r["end"]) for r in rr}),
                            "first_end": ends[0], "last_end": ends[-1],
                            "forms": ",".join(sorted({r["form"] for r in rr}))})
    return out


def write_csv(path, rows):
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    ua = os.environ.get(cfg["edgar"]["user_agent_env"], "").strip()
    if not ua or "@" not in ua:
        print(f"set {cfg['edgar']['user_agent_env']} in .env to a name and contact email, "
              f"e.g. '{cfg['edgar']['user_agent_env']}=Your Name you@example.com' (the SEC requires it)",
              file=sys.stderr)
        return 1
    headers = {"User-Agent": ua, "Accept-Encoding": "identity"}
    pause = float(cfg["edgar"].get("pause_seconds", 0.3))
    producers = {t: p for t, p in cfg["producers"].items() if p["source"] == "edgar"}
    wanted = wanted_concepts(cfg)

    try:
        ciks = lookup_ciks(headers)
    except Exception as e:  # noqa: BLE001
        print(f"could not read the SEC ticker list: {type(e).__name__}: {e}", file=sys.stderr)
        return 3
    time.sleep(pause)

    retrieved_at = now_utc()
    all_rows, inv, cov, failures = [], [], [], []
    for ticker, p in producers.items():
        cik = ciks.get(p["sec_ticker"].upper())
        if cik is None:
            print(f"FAIL  {ticker}: {p['sec_ticker']} not in the SEC ticker list", file=sys.stderr)
            failures.append(ticker)
            continue
        try:
            facts = json.loads(http_get(FACTS_URL.format(cik=cik), headers=headers))
        except Exception as e:  # noqa: BLE001
            print(f"FAIL  {ticker} (CIK {cik}): {type(e).__name__}: {e}", file=sys.stderr)
            failures.append(ticker)
            time.sleep(pause)
            continue
        rows, conflicts = extract(ticker, cik, facts, wanted)
        all_rows += rows
        inv += inventory(ticker, facts)
        cov += coverage(ticker, rows, cfg)
        forms = sorted({r["form"] for r in rows})
        print(f"ok    {ticker} (CIK {cik}, {facts.get('entityName', '')}): {len(rows)} facts kept, "
              f"forms {', '.join(forms) or '-'}" + (f", {conflicts} conflicting duplicates dropped" if conflicts else ""))
        time.sleep(pause)

    n = append_rows(EDGAR_FILE, EDGAR_COLUMNS, EDGAR_KEY, all_rows, retrieved_at)
    print(f"appended {n} new or changed rows to {EDGAR_FILE.relative_to(REPO)}")
    write_csv(OUT / "edgar_concepts.csv", inv)
    write_csv(OUT / "edgar_coverage.csv", cov)
    print(f"wrote {(OUT / 'edgar_concepts.csv').relative_to(REPO)} and edgar_coverage.csv")
    write_manifest()
    if too_many_failures(len(failures), len(producers)):
        return 3
    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
