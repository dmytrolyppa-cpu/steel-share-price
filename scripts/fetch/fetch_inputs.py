#!/usr/bin/env python3
"""
Update data/raw/inputs/inputs_daily.csv (append-only): energy, iron ore and steel
input series for US, EU, Japan and Korea.

Usage (from the repo root):
  export ENTSOE_TOKEN=...     # optional; without it the two EU power series fail
  python3 scripts/fetch/fetch_inputs.py [--start 2015-01-01]

Exit code: 0 if every series fetched, 2 if some failed, 3 if more than 30% failed.
"""
import argparse
import csv
import datetime as dt
import io
import os
import sys
import urllib.parse
import xml.etree.ElementTree as ET

from common import INPUT_FILE, SERIES_COLUMNS, SERIES_KEY, append_rows, http_get, now_utc, too_many_failures, write_manifest
from fetch_prices import fetch_ohlcv  # reuse the Yahoo parser

# series, source, identifier, frequency, unit, region, description
SERIES = [
    ("us_steel_mill_ppi", "fred", "WPU1017", "monthly", "index 1982=100", "US",
     "US PPI, steel mill products"),
    ("us_henry_hub_spot", "fred", "DHHNGSP", "daily", "USD/MMBtu", "US",
     "Henry Hub spot natural gas"),
    ("eu_gas_wb", "fred", "PNGASEUUSDM", "monthly", "USD/MMBtu", "EU",
     "Europe natural gas import price (World Bank)"),
    ("jp_lng_wb", "fred", "PNGASJPUSDM", "monthly", "USD/MMBtu", "JP",
     "Japan LNG import price (World Bank); also used as KR proxy"),
    ("iron_ore_wb", "fred", "PIORECRUSDM", "monthly", "USD/dmt", "GLOBAL",
     "Iron ore 62% Fe spot (World Bank)"),
    ("us_hrc_futures", "yahoo", "HRC=F", "daily", "USD/short ton", "US",
     "CME US hot-rolled coil futures, close"),
    ("iron_ore_futures", "yahoo", "TIO=F", "daily", "USD/dmt", "GLOBAL",
     "Iron ore 62% Fe futures, close"),
    ("ttf_gas_futures", "yahoo", "TTF=F", "daily", "EUR/MWh", "EU",
     "Dutch TTF natural gas futures, close"),
    ("henry_hub_futures", "yahoo", "NG=F", "daily", "USD/MMBtu", "US",
     "NYMEX Henry Hub natural gas futures, close"),
    ("eu_power_de_da", "entsoe", "10Y1001A1001A82H", "daily", "EUR/MWh", "EU",
     "Germany-Luxembourg day-ahead power, daily mean"),
    ("eu_power_fr_da", "entsoe", "10YFR-RTE------C", "daily", "EUR/MWh", "EU",
     "France day-ahead power, daily mean"),
]


def fetch_fred(series_id, start):
    q = urllib.parse.urlencode({"id": series_id, "cosd": start})
    text = http_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?{q}").decode("utf-8")
    rows = []
    reader = csv.reader(io.StringIO(text))
    next(reader, None)
    for rec in reader:
        if len(rec) < 2 or rec[1].strip() in ("", "."):
            continue  # FRED uses "." for missing
        rows.append((rec[0], rec[1]))
    if not rows:
        raise ValueError("no observations returned")
    return rows


def fetch_yahoo_close(symbol, start):
    return [(r["date"], r["close"]) for r in fetch_ohlcv(symbol, start)]


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def fetch_entsoe(domain, start, token):
    """Day-ahead prices as a daily mean (UTC date). One request per year."""
    import datetime as _dt
    daily = {}
    for year in range(int(start[:4]), _dt.date.today().year + 1):
        q = urllib.parse.urlencode({
            "securityToken": token, "documentType": "A44",
            "in_Domain": domain, "out_Domain": domain,
            "periodStart": f"{year}01010000", "periodEnd": f"{year + 1}01010000",
        })
        root = ET.fromstring(http_get(f"https://web-api.tp.entsoe.eu/api?{q}"))
        if _local(root.tag) == "Acknowledgement_MarketDocument":
            continue
        for ts in root:
            if _local(ts.tag) != "TimeSeries":
                continue
            for period in ts:
                if _local(period.tag) != "Period":
                    continue
                base, step = None, _dt.timedelta(hours=1)
                for el in period:
                    tag = _local(el.tag)
                    if tag == "timeInterval":
                        for sub in el:
                            if _local(sub.tag) == "start":
                                base = _dt.datetime.strptime(sub.text, "%Y-%m-%dT%H:%MZ")
                    elif tag == "resolution":
                        step = _dt.timedelta(minutes=15) if el.text == "PT15M" else _dt.timedelta(hours=1)
                if base is None:
                    continue
                for point in period:
                    if _local(point.tag) != "Point":
                        continue
                    pos = price = None
                    for sub in point:
                        if _local(sub.tag) == "position":
                            pos = int(sub.text)
                        elif _local(sub.tag) == "price.amount":
                            price = float(sub.text)
                    if pos is None or price is None:
                        continue
                    stamp = base + step * (pos - 1)
                    daily.setdefault(stamp.date().isoformat(), []).append(price)
    rows = [(d, repr(sum(v) / len(v))) for d, v in sorted(daily.items())]
    if not rows:
        raise ValueError("no ENTSO-E data (check token and bidding zone)")
    return rows


def main():
    p = argparse.ArgumentParser(description="Append daily input series.")
    p.add_argument("--start", default="2015-01-01", help="YYYY-MM-DD")
    a = p.parse_args()
    token = os.environ.get("ENTSOE_TOKEN", "")

    retrieved_at = now_utc()
    failures = []
    for name, src, ident, freq, unit, region, desc in SERIES:
        try:
            if src == "fred":
                pairs = fetch_fred(ident, a.start)
            elif src == "yahoo":
                pairs = fetch_yahoo_close(ident, a.start)
            elif src == "entsoe":
                if not token:
                    raise RuntimeError("ENTSOE_TOKEN not set")
                pairs = fetch_entsoe(ident, a.start, token)
            else:
                raise ValueError(f"unknown source {src}")
            rows = [{"date": d, "series": name, "value": v}
                    for d, v in pairs if d >= a.start]
            n = append_rows(INPUT_FILE, SERIES_COLUMNS, SERIES_KEY, rows, retrieved_at)
            print(f"ok    {name:20s} {ident:18s} fetched {len(rows):5d}  appended {n:5d}")
        except Exception as e:
            failures.append(name)
            print(f"FAIL  {name:20s} {ident:18s} {type(e).__name__}: {e}", file=sys.stderr)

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
