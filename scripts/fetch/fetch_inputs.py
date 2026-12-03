#!/usr/bin/env python3
"""
Update data/raw/inputs/inputs_daily.csv (append-only): energy, iron ore and steel
input series for US, EU, Japan and Korea.

Sources: FRED CSV endpoint (no key), Yahoo Finance chart endpoint (unofficial), ENTSO-E
(needs ENTSOE_TOKEN), and Sina Finance for Chinese futures: Dalian (DCE) coking coal, coke
and iron ore, Shanghai (SHFE) hot-rolled coil and rebar (unofficial, no key; the same
endpoint the akshare package reads).

Usage (from the repo root):
  export ENTSOE_TOKEN=...     # optional; without it the two EU power series fail
  python3 scripts/fetch/fetch_inputs.py [--start 2015-01-01] [--only name1,name2]

Exit code: 0 if every series fetched, 2 if some failed, 3 if more than 30% failed
(open-interest series are not counted for the 30% rule: they share their price's request).
"""
import argparse
import csv
import datetime as dt
import io
import json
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
    # Oil: EIA spot prices via FRED (no contract rolls)
    ("brent_spot", "fred", "DCOILBRENTEU", "daily", "USD/bbl", "GLOBAL",
     "Brent crude spot, Europe (EIA)"),
    ("wti_spot", "fred", "DCOILWTICO", "daily", "USD/bbl", "US",
     "WTI crude spot, Cushing (EIA); negative on 2020-04-20"),
    # Coking coal: no free daily benchmark, so two stand-ins
    ("coking_coal_dce", "sina", "JM0:close", "daily", "CNY/t", "CN",
     "Dalian coking coal futures, main contract, close (Sina)"),
    ("coking_coal_dce_oi", "sina", "JM0:oi", "daily", "contracts", "CN",
     "Dalian coking coal futures, main contract, open interest (Sina); for roll checks"),
    ("met_coal_hcc", "yahoo_adj", "HCC", "daily", "USD, adjusted", "US",
     "Warrior Met Coal share price, dividend-adjusted: a coking-coal proxy, not a coal price"),
    # Scrap: CME HMS 80/20 ferrous scrap CFR Turkey futures (thinly traded; monthly-average
    # contract like HRC), and the monthly US scrap PPI as a cross-check
    # Yahoo returns only the latest day for FSF=F (no history). Kept so that history
    # builds up from 2026-12-02; not used in the panel until there are a few years.
    ("scrap_hms_turkey_futures", "yahoo", "FSF=F", "daily", "USD/t", "GLOBAL",
     "CME HMS 80/20 ferrous scrap, CFR Turkey (Platts) futures, close; history only from 2026-11"),
    ("scrap_sims", "yahoo_adj_local", "SGM.AX", "daily", "AUD, adjusted", "GLOBAL",
     "Sims Ltd share price (ASX), dividend-adjusted: a scrap proxy, not a scrap price"),
    ("us_scrap_ppi", "fred", "WPU1012", "monthly", "index 1982=100", "US",
     "US PPI, iron and steel scrap"),
    # Freight: no free daily Baltic index history, so an ETF of dry-bulk freight futures
    ("freight_bdry", "yahoo_adj", "BDRY", "daily", "USD, adjusted", "GLOBAL",
     "Breakwave Dry Bulk Shipping ETF (capesize/panamax freight futures): a freight proxy"),
    # Chinese steel and raw-material futures, main (most active) contracts, from Sina
    # (same endpoint as Dalian coking coal). The first real steel product prices in the
    # pipeline. Open interest is kept for the roll checks in build_panel.py.
    ("cn_hrc_shfe", "sina", "HC0:close", "daily", "CNY/t", "CN",
     "Shanghai (SHFE) hot-rolled coil futures, main contract, close (Sina)"),
    ("cn_hrc_shfe_oi", "sina", "HC0:oi", "daily", "contracts", "CN",
     "SHFE hot-rolled coil futures, main contract, open interest (Sina); for roll checks"),
    ("cn_rebar_shfe", "sina", "RB0:close", "daily", "CNY/t", "CN",
     "Shanghai (SHFE) rebar futures, main contract, close (Sina)"),
    ("cn_rebar_shfe_oi", "sina", "RB0:oi", "daily", "contracts", "CN",
     "SHFE rebar futures, main contract, open interest (Sina); for roll checks"),
    ("iron_ore_dce", "sina", "I0:close", "daily", "CNY/t", "CN",
     "Dalian (DCE) iron ore futures, main contract, close (Sina)"),
    ("iron_ore_dce_oi", "sina", "I0:oi", "daily", "contracts", "CN",
     "DCE iron ore futures, main contract, open interest (Sina); for roll checks"),
    ("coke_dce", "sina", "J0:close", "daily", "CNY/t", "CN",
     "Dalian (DCE) metallurgical coke futures, main contract, close (Sina)"),
    ("coke_dce_oi", "sina", "J0:oi", "daily", "contracts", "CN",
     "DCE coke futures, main contract, open interest (Sina); for roll checks"),
    # US steel activity: Fed G.17 (monthly, seasonally adjusted, revised after release)
    ("us_steel_capu", "fred", "CAPUTLG3311A2S", "monthly", "percent of capacity", "US",
     "US capacity utilisation, iron and steel products (Fed G.17)"),
    ("us_steel_ip", "fred", "IPG3311A2S", "monthly", "index 2017=100", "US",
     "US industrial production, iron and steel products (Fed G.17)"),
    # Market risk indicators (regime controls), daily from FRED, posted with a lag of a day or two
    ("vix", "fred", "VIXCLS", "daily", "index points", "US",
     "CBOE Volatility Index (VIX), close"),
    ("us_hy_oas", "fred", "BAMLH0A0HYM2", "daily", "percent", "US",
     "ICE BofA US High Yield index, option-adjusted spread"),
    ("us_baa_10y", "fred", "BAA10Y", "daily", "percent", "US",
     "Moody's Baa corporate bond yield minus 10-year Treasury yield"),
    ("us_term_10y2y", "fred", "T10Y2Y", "daily", "percent", "US",
     "10-year minus 2-year Treasury constant-maturity yield; can be negative"),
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


def fetch_yahoo_adj(symbol, start):
    """Adjusted close, for shares and ETFs, so that dividends do not show as price drops."""
    rows = [(r["date"], r["adj_close"]) for r in fetch_ohlcv(symbol, start) if r["adj_close"] is not None]
    if not rows:
        raise ValueError("no adjusted closes returned")
    return rows


def fetch_yahoo_adj_local(symbol, start):
    """
    Adjusted close dated in the exchange's own time zone. Needed for Sydney: the ASX opens
    at 10:00 local, which is 23:00 UTC the day before in Australian summer, so a UTC date
    would put those bars a day early.
    """
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
    p2 = int(dt.datetime.now(dt.timezone.utc).timestamp())
    q = urllib.parse.urlencode({"period1": p1, "period2": p2, "interval": "1d", "events": "history"})
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{q}"
    return parse_yahoo_adj_local(json.loads(http_get(url)))


def parse_yahoo_adj_local(payload):
    from zoneinfo import ZoneInfo
    results = payload["chart"]["result"]
    if not results:
        raise ValueError("empty result (symbol may be wrong)")
    r = results[0]
    tz = ZoneInfo(r.get("meta", {}).get("exchangeTimezoneName") or "UTC")
    adj = ((r["indicators"].get("adjclose") or [{}])[0].get("adjclose")) or []
    out = {}
    for i, ts in enumerate(r.get("timestamp", [])):
        v = adj[i] if i < len(adj) else None
        if v is None:
            continue
        out[dt.datetime.fromtimestamp(ts, tz).date().isoformat()] = v
    if not out:
        raise ValueError("no adjusted closes returned")
    return sorted(out.items())


_SINA_CACHE = {}
SINA_FIELDS = {"close": "c", "settle": "s", "oi": "p"}


def parse_sina_kline(text):
    """Sina's JSONP answer: var _JM0=([{"d": date, "o","h","l","c","v","p","s"}, ...]);"""
    start = text.find("([")
    end = text.rfind("])")
    if start < 0 or end < 0:
        raise ValueError("unexpected Sina answer (no JSON array)")
    return json.loads(text[start + 1:end + 1])


def fetch_sina(ident, start):
    """
    Chinese futures daily data from Sina Finance. ident is "<symbol>:<field>", e.g. "JM0:close".
    "<code>0" is the main (most active) contract: JM0 coking coal, J0 coke, I0 iron ore (DCE),
    HC0 hot-rolled coil, RB0 rebar (SHFE). The main contract switches a few times a year,
    which causes jumps that build_panel.py removes. A bar dated D includes the night session
    of the evening before and closes at 15:00 Beijing time on D.
    """
    symbol, field = ident.split(":")
    if symbol not in _SINA_CACHE:
        url = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
               f"var%20_{symbol}=/InnerFuturesNewService.getDailyKLine?symbol={symbol}")
        _SINA_CACHE[symbol] = parse_sina_kline(http_get(url).decode("utf-8", "replace"))
    key = SINA_FIELDS[field]
    rows = [(r["d"], r[key]) for r in _SINA_CACHE[symbol]
            if r.get("d", "") >= start and r.get(key) not in (None, "")]
    if not rows:
        raise ValueError(f"no {field} values from Sina for {symbol}")
    return rows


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
    p.add_argument("--only", default="",
                   help="comma-separated series names to fetch (default: all). For trying a new series.")
    a = p.parse_args()
    token = os.environ.get("ENTSOE_TOKEN", "")

    selected = SERIES
    if a.only:
        wanted = [s.strip() for s in a.only.split(",") if s.strip()]
        unknown = sorted(set(wanted) - {s[0] for s in SERIES})
        if unknown:
            print(f"unknown series in --only: {', '.join(unknown)}", file=sys.stderr)
            return 1
        selected = [s for s in SERIES if s[0] in wanted]

    retrieved_at = now_utc()
    failures = []
    for name, src, ident, freq, unit, region, desc in selected:
        try:
            if src == "fred":
                pairs = fetch_fred(ident, a.start)
            elif src == "yahoo":
                pairs = fetch_yahoo_close(ident, a.start)
            elif src == "yahoo_adj":
                pairs = fetch_yahoo_adj(ident, a.start)
            elif src == "yahoo_adj_local":
                pairs = fetch_yahoo_adj_local(ident, a.start)
            elif src == "sina":
                pairs = fetch_sina(ident, a.start)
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
    # Open-interest series come from the same request as their price series, so they are
    # left out of the 30% rule; otherwise one Sina outage would count twice and stop the run.
    counted_total = sum(1 for s in selected if not s[0].endswith("_oi"))
    counted_failed = sum(1 for n in failures if not n.endswith("_oi"))
    if too_many_failures(counted_failed, counted_total):
        print(f"{counted_failed} of {counted_total} series failed (open interest not counted), "
              f"run treated as failed: {', '.join(failures)}", file=sys.stderr)
        return 3
    if failures:
        print(f"{len(failures)} series failed: {', '.join(failures)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
