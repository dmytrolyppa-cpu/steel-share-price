#!/usr/bin/env python3
"""
Point-in-time fundamentals panel from the raw filing facts (roadmap step 2).

Reads data/raw/fundamentals/edgar_facts.csv and edinet_facts.csv (latest version per key),
configs/fundamentals.yaml and the share prices, and writes data/processed/fundamentals/:

  fundamentals_long.csv     one row per company, item and period: the value as first
                            reported (with its filing date) and as last reported, and
                            whether it was restated
  fundamentals_periods.csv  one row per company and reporting period: single-period flows
                            (a quarter or a half), trailing-twelve-month flows and period-end
                            balances, all as first reported, with the report's filing date
  fundamentals_daily.csv    one row per company and trading day: the latest figures that
                            were public before that day (a report counts from the next
                            trading day after its filing date) and valuation ratios from
                            the day's close (P/B, EV/EBITDA, earnings and FCF yields, net
                            debt/EBITDA, ROE, margins, payout yields, growth)
  fundamentals_monthly.csv  the daily file at each month's last trading day
  fundamentals_quality.md   coverage, restatements, share splits, consistency checks and,
                            for Japanese IFRS years, candidate debt elements

How periods are built:
- Flows in 10-Q and Japanese quarterly reports are year-to-date. A single period is the
  difference between consecutive year-to-date values with the same start (Q4 = year minus
  nine months; second half = year minus first half). Directly reported quarters are used
  where they exist.
- Trailing twelve months: a reported 12-month figure ending at that date, otherwise the
  single periods that tile the last 12 months exactly; missing if they do not.
- Point in time uses first-reported values: later restatements are kept in
  fundamentals_long.csv but never leak into earlier dates.
- Share counts are put on today's basis across splits (detected from jumps in the count),
  because the price file's close is split-adjusted.

Usage (from the repo root):
  python3 scripts/features/build_fundamentals.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
OUT = REPO / "data" / "processed" / "fundamentals"
CONFIG = REPO / "configs" / "fundamentals.yaml"
FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "6-K", "6-K/A"}
FLOW_ITEMS = ["revenue", "cost_of_sales", "operating_income", "pretax_income", "net_income", "interest_expense",
              "d_and_a", "cfo", "capex", "buybacks", "dividends"]
STOCK_ITEMS = ["assets", "equity", "cash", "debt", "inventory"]
CURRENCY = {"edgar": "USD", "edinet": "JPY"}
DAY = pd.Timedelta(days=1)
MAX_AGE_DAYS = 460      # a flow whose period ended more than ~15 months before the date is stale: dropped
MAX_AGE_STOCK = 460     # balances and share counts too (annual-only filers report balances once a year)

notes = []


def latest_versions(df, key):
    return df.sort_values("retrieved_at").drop_duplicates(key, keep="last")


def months_between(start, end):
    return np.round(((end - start).dt.days + 1) / 30.4375).astype("Int64")


# --------------------------------------------------------------------------- EDGAR

def edgar_long(cfg):
    path = RAW / "fundamentals" / "edgar_facts.csv"
    if not path.exists():
        return pd.DataFrame()
    f = pd.read_csv(path, dtype=str)
    f = latest_versions(f, ["ticker", "taxonomy", "concept", "unit", "start", "end", "accn"])
    f = f[f["form"].isin(FORMS)]
    cand = {}
    for tax, items in cfg["edgar"]["concepts"].items():
        for item, concepts in items.items():
            for i, c in enumerate(concepts):
                cand[(tax, c)] = (item, i)
    keys = list(zip(f["taxonomy"], f["concept"]))
    f["item"] = [cand.get(k, (None, None))[0] for k in keys]
    f["pref"] = [cand.get(k, (None, None))[1] for k in keys]
    f = f.dropna(subset=["item"])
    # cover-page share counts are a separate item; balance-sheet counts are the fallback
    f.loc[f["item"] == "shares_outstanding_cover", ["item", "pref"]] = ["shares_out", -1]
    f.loc[f["item"] == "shares_outstanding", "item"] = "shares_out"
    out = pd.DataFrame({
        "ticker": f["ticker"], "item": f["item"], "pref": f["pref"].astype(int),
        "src": f["taxonomy"] + ":" + f["concept"],
        "start": pd.to_datetime(f["start"].replace("", np.nan)), "end": pd.to_datetime(f["end"]),
        "value": pd.to_numeric(f["value"], errors="coerce"), "filed": pd.to_datetime(f["date"]),
        "source": "edgar"})
    out = out.dropna(subset=["value"])
    # a zero revenue, asset, equity or share figure is a tagging error (seen in some 6-K filings)
    return out[~((out["value"] == 0) & out["item"].isin(["revenue", "assets", "equity", "shares_out"]))]


# --------------------------------------------------------------------------- EDINET

def fy_start(end, month):
    y = end.year if end.month >= month else end.year - 1
    return pd.Timestamp(year=y, month=month, day=1)


DOC_CONTEXTS = {
    "annual": (["CurrentYearDuration"], ["CurrentYearInstant"]),
    "quarterly": (["CurrentYTDDuration"], ["CurrentQuarterInstant"]),
    "semiannual": (["InterimDuration", "CurrentYTDDuration"], ["InterimInstant", "CurrentQuarterInstant"]),
}


def edinet_long(cfg):
    path = RAW / "fundamentals" / "edinet_facts.csv"
    if not path.exists():
        return pd.DataFrame(), pd.DataFrame()
    f = pd.read_csv(path, dtype=str)
    f = latest_versions(f, ["ticker", "doc_id", "element", "context", "unit"])
    f = f[f["doc_type"].isin(DOC_CONTEXTS)]           # originals only; amendments have no period in the list
    f["value"] = pd.to_numeric(f["value"], errors="coerce")
    pcfg = cfg["panel"]
    items = pcfg["edinet_items"]
    sums = pcfg.get("edinet_sums", {})
    debt_ifrs = pcfg.get("edinet_debt_ifrs", {})
    extra = pcfg.get("edinet_extra", {}) or {}
    eps_els = pcfg.get("edinet_eps", [])
    rows, debt_cands = [], []
    for (ticker, doc_id), g in f.groupby(["ticker", "doc_id"]):
        m0 = g.iloc[0]
        kind = m0["doc_type"]
        fym = int(pcfg["fiscal_year_start_month"].get(ticker, 4))
        p_start, p_end = pd.Timestamp(m0["period_start"]), pd.Timestamp(m0["period_end"])
        if kind == "annual":
            start, end = p_start, p_end
        elif kind == "quarterly":
            end = p_end
            start = fy_start(end, fym)
        else:                                          # semiannual: the list gives the fiscal year
            start = p_start
            end = start + pd.DateOffset(months=6) - DAY
        filed = pd.Timestamp(m0["date"])
        flow_ctx, stock_ctx = DOC_CONTEXTS[kind]
        # company extension elements change prefix with the report type (asr, q1r, ssr...):
        # they can also be named as "*:LocalName" in the config
        keys = [("*:" + e.split(":", 1)[1]) if "_E" in e.split(":", 1)[0] else e for e in g["element"]]
        g = g.assign(key=keys)
        flow = {}
        for c in reversed(flow_ctx):
            flow.update(dict(zip(g.loc[g["context"] == c, "key"], g.loc[g["context"] == c, "value"])))
        stock = {}
        for c in reversed(stock_ctx):
            stock.update(dict(zip(g.loc[g["context"] == c, "key"], g.loc[g["context"] == c, "value"])))

        def add(item, value, src, pref, is_flow):
            if value is None or pd.isna(value):
                return
            rows.append({"ticker": ticker, "item": item, "pref": pref, "src": src,
                         "start": start if is_flow else pd.NaT, "end": end, "value": float(value),
                         "filed": filed, "source": "edinet"})

        for item, cands in items.items():
            is_flow = item in FLOW_ITEMS
            pool = flow if is_flow else stock
            cands = list((extra.get(ticker) or {}).get(item, [])) + list(cands)
            for i, el in enumerate(cands):
                if el in pool and pd.notna(pool[el]):
                    add(item, pool[el], el, i, is_flow)
                    break
        for item, parts in sums.items():
            is_flow = item in FLOW_ITEMS
            pool = flow if is_flow else stock
            total, ok, any_present = 0.0, True, False
            for el, sign in parts:
                optional = el.startswith("?")
                el = el.lstrip("?")
                if el in pool and pd.notna(pool[el]):
                    total += sign * pool[el]
                    any_present = True
                elif not optional:
                    ok = False
            if ok and any_present:
                add(item, total, "sum: " + " ".join(p[0].lstrip("?") for p in parts), 50, is_flow)
        listed = debt_ifrs.get(ticker) or []
        alternatives = listed if listed and isinstance(listed[0], list) else ([listed] if listed else [])
        for alt in alternatives:                       # the first set fully present is used
            if all(el in stock for el in alt):
                add("debt", sum(stock[el] for el in alt), "sum: " + " ".join(alt), 0, False)
                break
        iss = next((stock[e] for e in items.get("shares_issued", []) if e in stock), None)
        tre = next((stock[e] for e in items.get("shares_treasury", []) if e in stock), None)
        if iss is not None:
            add("shares_out", iss - (tre or 0), "issued less treasury", 0, False)
        else:
            ni = next((flow[e] for e in items.get("net_income", []) if e in flow), None)
            eps = next((flow[e] for e in eps_els if e in flow), None)
            if ni is not None and eps and abs(eps) >= 1 and abs(ni) > 0:
                add("shares_out", ni / eps, "estimated: net income / basic EPS (weighted average)", 5, False)
        # candidates for the report: balance-sheet lines named like bonds or borrowings, and
        # cash-flow lines named like purchases of fixed assets (capital expenditure)
        for kind_, ctxs, pat, epat in (
                ("debt", stock_ctx, "社債|借入|コマーシャル|有利子|リース負債", r"Bond|Borrowing|CommercialPaper|InterestBearing"),
                ("capex", flow_ctx, "有形固定資産.*取得|固定資産の取得|設備投資",
                 r"PurchaseOf.*(?:PropertyPlant|NonCurrentAssets|NoncurrentAssets)|CapitalExpenditure")):
            # item names are blank for company extension elements, so match element names too
            gg = g[g["context"].isin(ctxs) & (g["item_name"].str.contains(pat, na=False) |
                                              g["key"].str.contains(epat, regex=True, na=False))]
            if kind_ == "debt":
                gg = gg[~gg["element"].str.contains("CF", na=False)]
            for _, r in gg.iterrows():
                debt_cands.append({"kind": kind_, "ticker": ticker, "period_end": end.date(), "element": r["key"],
                                   "item_name": r["item_name"], "value": r["value"]})
    out = pd.DataFrame(rows)
    out = out[~out["item"].isin(["shares_issued", "shares_treasury"])] if not out.empty else out
    return out, pd.DataFrame(debt_cands)


# --------------------------------------------------------------------------- periods

def select(long):
    """One value per company, item and period: preferred source concept, first and last report."""
    long = long.copy()
    long["start_key"] = long["start"].fillna(pd.Timestamp("1900-01-01"))
    best = long.groupby(["ticker", "item", "start_key", "end"])["pref"].transform("min")
    long = long[long["pref"] == best].sort_values("filed")
    g = long.groupby(["ticker", "item", "start_key", "end"], sort=False)
    first = g.first()
    last = g.last()
    out = first[["start", "value", "filed", "src", "source"]].rename(columns={"value": "value_first", "filed": "filed_first"})
    out["value_latest"] = last["value"]
    out["filed_latest"] = last["filed"]
    out = out.reset_index().drop(columns="start_key")
    out["months"] = months_between(out["start"], out["end"])
    rel = (out["value_latest"] - out["value_first"]).abs() / out["value_first"].abs().clip(lower=1e-9)
    out["restated"] = (rel > 0.005) & out["filed_latest"].gt(out["filed_first"])
    return out


def combine_debt(sel):
    """SEC filers split debt into current and non-current lines: debt is their sum (the
    current part counts as zero when a period reports only the non-current line)."""
    cur = sel[sel["item"] == "debt_current"].set_index(["ticker", "end"])
    non = sel[sel["item"] == "debt_noncurrent"].set_index(["ticker", "end"])
    if non.empty:
        return sel
    j = non.join(cur[["value_first", "value_latest", "filed_first", "filed_latest"]], rsuffix="_c", how="left")
    have = sel[sel["item"] == "debt"].set_index(["ticker", "end"]).index
    j = j[~j.index.isin(have)].reset_index()
    add = pd.DataFrame({"ticker": j["ticker"], "item": "debt", "start": pd.NaT, "end": j["end"],
                        "value_first": j["value_first"] + j["value_first_c"].fillna(0),
                        "filed_first": j[["filed_first", "filed_first_c"]].max(axis=1),
                        "value_latest": j["value_latest"] + j["value_latest_c"].fillna(0),
                        "filed_latest": j[["filed_latest", "filed_latest_c"]].max(axis=1),
                        "src": "sum: current + non-current debt", "source": j["source"],
                        "months": pd.NA, "restated": j["restated"]})
    return pd.concat([sel, add], ignore_index=True)


def derive_operating_income(sel):
    """Nucor reports no operating income line: use pretax income plus interest expense."""
    have = sel[sel["item"] == "operating_income"].set_index(["ticker", "start", "end"]).index
    pre = sel[sel["item"] == "pretax_income"].set_index(["ticker", "start", "end"])
    intr = sel[sel["item"] == "interest_expense"].set_index(["ticker", "start", "end"])
    both = pre.join(intr[["value_first", "value_latest", "filed_first", "filed_latest"]], rsuffix="_i", how="inner")
    both = both[~both.index.isin(have)]
    if both.empty:
        return sel
    d = both.reset_index()
    add = pd.DataFrame({"ticker": d["ticker"], "item": "operating_income", "start": d["start"], "end": d["end"],
                        "value_first": d["value_first"] + d["value_first_i"],
                        "filed_first": d[["filed_first", "filed_first_i"]].max(axis=1),
                        "value_latest": d["value_latest"] + d["value_latest_i"],
                        "filed_latest": d[["filed_latest", "filed_latest_i"]].max(axis=1),
                        "src": "derived: pretax income + interest expense", "source": d["source"],
                        "months": d["months"], "restated": d["restated"]})
    notes.append(f"operating income derived as pretax income + interest expense for: "
                 f"{', '.join(sorted(add['ticker'].unique()))} ({len(add)} periods)")
    return pd.concat([sel, add], ignore_index=True)


def singles(dur):
    """Single-period flows from year-to-date figures (one company and item)."""
    out = []
    for start, g in dur.groupby("start"):
        g = g.sort_values("end")
        prev = None
        for r in g.itertuples():
            if prev is None:
                if r.months in (3, 6, 12):
                    out.append((start, r.end, int(r.months), r.value_first, r.filed_first, r.value_latest, "reported"))
            else:
                m = int(r.months - prev.months)
                if m > 0 and m % 3 == 0:
                    out.append((prev.end + DAY, r.end, m, r.value_first - prev.value_first,
                                max(r.filed_first, prev.filed_first), r.value_latest - prev.value_latest, "derived"))
            prev = r
    s = pd.DataFrame(out, columns=["start", "end", "months", "value", "filed", "value_latest", "how"])
    if s.empty:
        return s
    s["rank"] = (s["how"] == "derived").astype(int)
    s = s.sort_values(["start", "end", "rank"]).drop_duplicates(["start", "end"]).drop(columns="rank")
    return s[s["months"] < 12].reset_index(drop=True)


def ttm(dur, sing):
    """Trailing-twelve-month value at each period end, as first reported."""
    ends = sorted(set(sing["end"]).union(dur.loc[dur["months"] == 12, "end"]))
    by_end = {e: g for e, g in sing.groupby("end")}
    annual = dur[dur["months"] == 12].set_index("end")
    rows = []
    for e in ends:
        if e in annual.index:
            a = annual.loc[[e]].iloc[0]
            rows.append((e, a["value_first"], a["filed_first"], "reported 12 months"))
            continue
        cursor, remaining, parts = e, 12, []
        while remaining > 0:
            g = by_end.get(cursor)
            if g is None:
                break
            g = g[g["months"] <= remaining]
            if g.empty:
                break
            # longest piece first; among equals, one that connects to the previous period
            # (filers sometimes tag the same quarter with two start dates), then the earliest filed
            links = g["start"].map(lambda st: (st - DAY) in by_end or int(remaining) == 0)
            g = g.assign(link=links | (g["months"] == remaining)).sort_values(["months", "link", "filed"],
                                                                                 ascending=[False, False, True])
            s = g.iloc[0]
            parts.append(s)
            remaining -= int(s["months"])
            cursor = s["start"] - DAY
        if remaining == 0:
            rows.append((e, sum(p["value"] for p in parts), max(p["filed"] for p in parts),
                         "+".join(str(int(p["months"])) for p in parts)))
    return pd.DataFrame(rows, columns=["end", "value", "filed", "how"])


def build_periods(sel):
    flows, ttms, stocks = [], [], []
    for (ticker, item), g in sel.groupby(["ticker", "item"]):
        if item in FLOW_ITEMS:
            dur = g.dropna(subset=["start"])
            dur = dur[dur["months"].isin([3, 6, 9, 12])]
            s = singles(dur)
            if not s.empty:
                flows.append(s.assign(ticker=ticker, item=item))
            t = ttm(dur, s if not s.empty else pd.DataFrame(columns=["start", "end", "months", "value", "filed"]))
            if not t.empty:
                ttms.append(t.assign(ticker=ticker, item=item))
        else:
            inst = g[g["start"].isna()]
            stocks.append(pd.DataFrame({"ticker": ticker, "item": item, "end": inst["end"],
                                        "value": inst["value_first"], "filed": inst["filed_first"]}))
    return (pd.concat(flows, ignore_index=True) if flows else pd.DataFrame(),
            pd.concat(ttms, ignore_index=True) if ttms else pd.DataFrame(),
            pd.concat(stocks, ignore_index=True) if stocks else pd.DataFrame())


def split_adjust(sh):
    """Put share counts on today's basis. Returns adjusted frame and the splits found."""
    sh = sh.sort_values(["end", "filed"]).drop_duplicates("end", keep="first").reset_index(drop=True)
    # drop one-off spikes (a count that jumps and comes straight back, e.g. a filing that
    # reported a share consolidation in old units) before looking for splits
    v = sh["value"].to_numpy()
    keep = np.ones(len(sh), dtype=bool)
    for i in range(1, len(sh) - 1):
        a, b = v[i] / v[i - 1], v[i + 1] / v[i]
        if (a > 1.8 or a < 0.55) and abs(a * b - 1) < 0.1:
            keep[i] = False
    sh = sh[keep].reset_index(drop=True)
    factors, found = np.ones(len(sh)), []
    v = sh["value"].to_numpy()
    for i in range(1, len(sh)):
        r = v[i] / v[i - 1]
        f = None
        if r > 1.8 and abs(r - round(r)) < 0.05 * r:
            f = round(r)
        elif r < 0.55 and abs(1 / r - round(1 / r)) < 0.05 / r:
            f = 1 / round(1 / r)
        if f:
            factors[:i] *= f
            found.append((sh["end"].iloc[i - 1].date(), sh["end"].iloc[i].date(), f))
    sh["value_adj"] = v * factors
    return sh, found


# --------------------------------------------------------------------------- daily

def asof(dates, series, max_age=MAX_AGE_DAYS):
    """Value of the latest period public strictly before each date (series: end, filed, value)."""
    s = series.dropna(subset=["value"]).sort_values(["filed", "end"])
    s = s[s["end"] > s["end"].cummax().shift(fill_value=pd.Timestamp("1900-01-01"))]  # drop late copies of old periods
    left = pd.DataFrame({"date": dates})
    m = pd.merge_asof(left, s[["filed", "end", "value"]].rename(columns={"filed": "fd"}),
                      left_on="date", right_on="fd", allow_exact_matches=False, direction="backward")
    stale = (m["date"] - m["end"]).dt.days > max_age
    m.loc[stale, ["value", "end", "fd"]] = np.nan
    return m


def daily_panel(flows, ttms, stocks, shares, prices, cfg):
    out = []
    for ticker, p in prices.groupby("ticker"):
        src = cfg["producers"].get(ticker, {}).get("source")
        if src not in CURRENCY:
            continue
        dates = p["date"].sort_values().reset_index(drop=True)
        d = pd.DataFrame({"date": dates, "ticker": ticker, "currency": CURRENCY[src]})
        d["close"] = p.set_index("date").loc[dates, "close"].to_numpy()
        for item in FLOW_ITEMS:
            t = ttms[(ttms["ticker"] == ticker) & (ttms["item"] == item)] if not ttms.empty else ttms
            if len(t):
                m = asof(dates, t)
                d[f"{item}_ttm"] = m["value"].to_numpy()
                if item == "revenue":
                    d["period_end"] = m["end"].to_numpy()
                    d["report_date"] = m["fd"].to_numpy()
        for item in STOCK_ITEMS:
            s = stocks[(stocks["ticker"] == ticker) & (stocks["item"] == item)] if not stocks.empty else stocks
            if len(s):
                d[item] = asof(dates, s, MAX_AGE_STOCK)["value"].to_numpy()
        sh = shares[shares["ticker"] == ticker] if not shares.empty else shares
        if len(sh):
            d["shares_out"] = asof(dates, sh.rename(columns={"value_adj": "v"})[["end", "filed", "v"]]
                                   .rename(columns={"v": "value"}), MAX_AGE_STOCK)["value"].to_numpy()
        # revenue and net income a year before the current period end, for growth
        for item in ("revenue", "net_income"):
            t = ttms[(ttms["ticker"] == ticker) & (ttms["item"] == item)] if not ttms.empty else ttms
            if len(t) and "period_end" in d:
                ends, vals = t["end"].to_numpy(), t["value"].to_numpy()
                ly = {}
                for e in pd.to_datetime(pd.Series(d["period_end"]).dropna().unique()):
                    target = np.datetime64(e - pd.DateOffset(years=1))
                    gap = np.abs(ends - target)
                    i = int(np.argmin(gap)) if len(gap) else -1
                    ly[e] = vals[i] if i >= 0 and gap[i] <= np.timedelta64(10, "D") else np.nan
                d[f"{item}_ttm_ly"] = pd.to_datetime(d["period_end"]).map(ly)
        out.append(d)
    if not out:
        return pd.DataFrame()
    d = pd.concat(out, ignore_index=True)
    for c in FLOW_ITEMS:
        if f"{c}_ttm" not in d:
            d[f"{c}_ttm"] = np.nan
    for c in STOCK_ITEMS + ["shares_out", "revenue_ttm_ly", "net_income_ttm_ly"]:
        if c not in d:
            d[c] = np.nan
    d["market_cap"] = d["close"] * d["shares_out"]
    d["ev"] = d["market_cap"] + d["debt"] - d["cash"]
    d["ebitda_ttm"] = d["operating_income_ttm"] + d["d_and_a_ttm"]
    pos = lambda s: s.where(s > 0)  # noqa: E731
    d["pb"] = d["market_cap"] / pos(d["equity"])
    d["ev_ebitda"] = d["ev"] / pos(d["ebitda_ttm"])
    d["earnings_yield"] = d["net_income_ttm"] / d["market_cap"]
    d["fcf_yield"] = (d["cfo_ttm"] - d["capex_ttm"]) / d["market_cap"]
    d["net_debt_ebitda"] = (d["debt"] - d["cash"]) / pos(d["ebitda_ttm"])
    d["roe_ttm"] = d["net_income_ttm"] / pos(d["equity"])
    d["operating_margin_ttm"] = d["operating_income_ttm"] / pos(d["revenue_ttm"])
    d["ebitda_margin_ttm"] = d["ebitda_ttm"] / pos(d["revenue_ttm"])
    d["buyback_yield"] = d["buybacks_ttm"] / d["market_cap"]
    d["dividend_yield"] = d["dividends_ttm"] / d["market_cap"]
    d["shareholder_yield"] = d[["buyback_yield", "dividend_yield"]].sum(axis=1, min_count=1)
    d["revenue_growth_yoy"] = d["revenue_ttm"] / pos(d["revenue_ttm_ly"]) - 1
    d["earnings_change_yoy"] = (d["net_income_ttm"] - d["net_income_ttm_ly"]) / pos(d["equity"])
    d["days_since_report"] = (d["date"] - pd.to_datetime(d.get("report_date"))).dt.days
    return d


# --------------------------------------------------------------------------- quality

def quality(sel, flows, ttms, stocks, shares, splits, debt_cands, daily, cfg):
    L = ["# Fundamentals panel: quality report", "",
         "Generated by `scripts/features/build_fundamentals.py`. Values are as first reported; restated values "
         "are kept in `fundamentals_long.csv`.", ""]
    if notes:
        L += ["## Notes", ""] + [f"- {n}" for n in notes] + [""]
    L += ["## Coverage (trailing-twelve-month flows and balances, by period end)", "",
          "| ticker | currency | first period | last period | periods with revenue TTM | net income TTM | equity | debt | shares |",
          "|---|---|---|---|---|---|---|---|---|"]
    for t, p in cfg["producers"].items():
        if p["source"] not in CURRENCY:
            continue
        tt = ttms[ttms["ticker"] == t] if not ttms.empty else ttms
        st = stocks[stocks["ticker"] == t] if not stocks.empty else stocks
        rv = tt[tt["item"] == "revenue"]
        cnt = lambda df, i: int((df["item"] == i).sum()) if len(df) else 0  # noqa: E731
        sh = shares[shares["ticker"] == t] if not shares.empty else shares
        L.append(f"| {t} | {CURRENCY[p['source']]} | {rv['end'].min().date() if len(rv) else '-'} | "
                 f"{rv['end'].max().date() if len(rv) else '-'} | {len(rv)} | {cnt(tt, 'net_income')} | "
                 f"{cnt(st, 'equity')} | {cnt(st, 'debt')} | {len(sh)} |")
    L += ["", "## Items by company: periods and source concepts", ""]
    piv = sel.groupby(["ticker", "item"]).agg(periods=("end", "nunique"), first=("end", "min"), last=("end", "max"),
                                              sources=("src", lambda s: ", ".join(sorted(set(s))[:3]))).reset_index()
    L += ["| ticker | item | periods | first | last | source concepts |", "|---|---|---|---|---|---|"]
    for _, r in piv.iterrows():
        L.append(f"| {r['ticker']} | {r['item']} | {r['periods']} | {r['first'].date()} | {r['last'].date()} | {r['sources']} |")
    rs = sel[sel["restated"]]
    L += ["", f"## Restatements: {len(rs)} values later reported differently (more than 0.5%)", ""]
    if len(rs):
        L += ["| ticker | item | period end | first | latest | first filed | latest filed |", "|---|---|---|---|---|---|---|"]
        rs = rs.assign(rel=(rs["value_latest"] - rs["value_first"]).abs() / rs["value_first"].abs())
        for _, r in rs.sort_values("rel", ascending=False).head(15).iterrows():
            L.append(f"| {r['ticker']} | {r['item']} | {r['end'].date()} | {r['value_first']:,.0f} | {r['value_latest']:,.0f} | "
                     f"{r['filed_first'].date()} | {r['filed_latest'].date()} |")
    L += ["", "## Share splits found from jumps in the share count", ""]
    L += [f"- {t}: between {a} and {b}, factor {f:g}" for t, a, b, f in splits] or ["- none"]
    # consistency: TTM from single periods against reported annual figures
    chk = []
    for (t, item), g in sel[sel["item"].isin(["revenue", "net_income"]) & (sel["months"] == 12)].groupby(["ticker", "item"]):
        s = flows[(flows["ticker"] == t) & (flows["item"] == item)] if not flows.empty else flows
        for r in g.itertuples():
            parts = s[(s["start"] >= r.start) & (s["end"] <= r.end)]
            if len(parts) and parts["months"].sum() == 12:
                chk.append(abs(parts["value"].sum() - r.value_first) / max(abs(r.value_first), 1))
    L += ["", "## Consistency", "",
          f"- Annual revenue and net income against the sum of their single periods: {len(chk)} years checked, "
          f"largest gap {max(chk) if chk else 0:.2%} (single periods are differences of year-to-date figures, so "
          "they add up by construction unless a year-to-date figure was missing)."]
    if not daily.empty:
        d = daily.sort_values(["ticker", "date"])
        g = d.groupby("ticker")
        jump = (g["market_cap"].pct_change() - g["close"].pct_change()).abs()
        big = d[jump > 0.25]
        L.append(f"- Days where market cap moved more than 25 points beyond the share price (a sign of a share-count "
                 f"basis problem): {len(big)}" + (": " + ", ".join(f"{r.ticker} {r.date.date()}" for r in big.head(8).itertuples())
                                                  if len(big) else ""))
        last = d.groupby("ticker").tail(1)
        L += ["", "## Latest values", "",
              "| ticker | date | market cap (bn) | P/B | EV/EBITDA | earnings yield | FCF yield | net debt/EBITDA | ROE | op. margin |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        f = lambda v, fmt: "" if pd.isna(v) else fmt.format(v)  # noqa: E731
        for r in last.itertuples():
            L.append(f"| {r.ticker} | {r.date.date()} | {f(r.market_cap / 1e9, '{:,.1f}')} {r.currency} | {f(r.pb, '{:.2f}')} | "
                     f"{f(r.ev_ebitda, '{:.1f}')} | {f(r.earnings_yield, '{:.1%}')} | {f(r.fcf_yield, '{:.1%}')} | "
                     f"{f(r.net_debt_ebitda, '{:.2f}')} | {f(r.roe_ttm, '{:.1%}')} | {f(r.operating_margin_ttm, '{:.1%}')} |")
    for kind_, title, setting in (("debt", "Debt candidates (balance-sheet lines named like bonds or borrowings)",
                                   "`panel: edinet_debt_ifrs` to the elements that add up to total bonds and borrowings"),
                                  ("capex", "Capex candidates (cash-flow lines named like purchases of fixed assets)",
                                   "`panel: edinet_extra: <ticker>: capex` to the element for purchases of property, plant and equipment")):
        if debt_cands is None or debt_cands.empty:
            break
        cand = debt_cands[debt_cands["kind"] == kind_]
        if cand.empty:
            continue
        dc = cand.groupby(["ticker", "element", "item_name"]).agg(reports=("period_end", "nunique"),
                                                                   first=("period_end", "min"), last=("period_end", "max"),
                                                                   last_value=("value", "last")).reset_index()
        L += ["", f"## {title}", "", f"Set {setting} in configs/fundamentals.yaml, where the standard elements are missing.", "",
              "| ticker | element | name | reports | first | last | last value |", "|---|---|---|---|---|---|---|"]
        for r in dc.itertuples():
            L.append(f"| {r.ticker} | {r.element} | {r.item_name} | {r.reports} | {r.first} | {r.last} | {r.last_value:,.0f} |")
    if False:
        dc = debt_cands.groupby(["ticker", "element", "item_name"]).agg(reports=("period_end", "nunique"),
                                                                         first=("period_end", "min"), last=("period_end", "max"),
                                                                         last_value=("value", "last")).reset_index()
        L += ["", "## Debt candidates (EDINET balance-sheet lines named like bonds or borrowings)", "",
              "Set `panel: edinet_debt_ifrs` in configs/fundamentals.yaml to the elements that add up to total "
              "bonds and borrowings for each company's IFRS years.", "",
              "| ticker | element | name | reports | first | last | last value |", "|---|---|---|---|---|---|---|"]
        for r in dc.itertuples():
            L.append(f"| {r.ticker} | {r.element} | {r.item_name} | {r.reports} | {r.first} | {r.last} | {r.last_value:,.0f} |")
    (OUT / "fundamentals_quality.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    ed = edgar_long(cfg)
    ej, debt_cands = edinet_long(cfg)
    long = pd.concat([x for x in (ed, ej) if len(x)], ignore_index=True)
    if long.empty:
        print("no fundamentals facts: run the fetchers first", file=sys.stderr)
        return 1
    sel = select(long)
    sel = derive_operating_income(sel)
    sel = combine_debt(sel)
    flows, ttms, stocks = build_periods(sel[sel["item"] != "shares_out"])
    for c, df in (("value", flows), ("value", ttms), ("value", stocks)):
        if not df.empty:
            df.loc[df["item"].isin(cfg["panel"]["positive_items"]), c] = df.loc[df["item"].isin(cfg["panel"]["positive_items"]), c].abs()
    shares_raw = sel[sel["item"] == "shares_out"]
    sh_list, splits = [], []
    for t, g in shares_raw.groupby("ticker"):
        s = pd.DataFrame({"ticker": t, "end": g["end"], "value": g["value_first"], "filed": g["filed_first"]})
        s, found = split_adjust(s)
        sh_list.append(s)
        splits += [(t, *x) for x in found]
    shares = pd.concat(sh_list, ignore_index=True) if sh_list else pd.DataFrame()

    prices = pd.read_csv(RAW / "prices" / "shares_daily.csv", dtype={"ticker": str})
    prices = latest_versions(prices, ["date", "ticker"])
    prices["date"] = pd.to_datetime(prices["date"])
    prices["close"] = pd.to_numeric(prices["close"], errors="coerce")
    prices = prices.dropna(subset=["close"])
    daily = daily_panel(flows, ttms, stocks, shares, prices, cfg)

    # outputs
    sel.sort_values(["ticker", "item", "end"]).to_csv(OUT / "fundamentals_long.csv", index=False, float_format="%.6g")
    wide = []
    if not flows.empty:
        q = flows.pivot_table(index=["ticker", "end"], columns="item", values="value", aggfunc="first")
        q.columns = [f"{c}_single" for c in q.columns]
        mo = flows.groupby(["ticker", "end"])["months"].min().rename("single_months")
        wide.append(q.join(mo))
    if not ttms.empty:
        t = ttms.pivot_table(index=["ticker", "end"], columns="item", values="value", aggfunc="first")
        t.columns = [f"{c}_ttm" for c in t.columns]
        wide.append(t)
        rd = ttms.groupby(["ticker", "end"])["filed"].min().rename("report_date")
        wide.append(rd.to_frame())
    if not stocks.empty:
        s = stocks.pivot_table(index=["ticker", "end"], columns="item", values="value", aggfunc="first")
        wide.append(s)
    per = pd.concat(wide, axis=1).reset_index().rename(columns={"end": "period_end"})
    per.sort_values(["ticker", "period_end"]).to_csv(OUT / "fundamentals_periods.csv", index=False, float_format="%.6g")
    if not daily.empty:
        daily.sort_values(["ticker", "date"]).to_csv(OUT / "fundamentals_daily.csv", index=False, float_format="%.6g")
        mon = daily.assign(month=daily["date"].dt.to_period("M")).sort_values("date").groupby(["ticker", "month"]).tail(1)
        mon.drop(columns="month").to_csv(OUT / "fundamentals_monthly.csv", index=False, float_format="%.6g")
    quality(sel, flows, ttms, stocks, shares, splits, debt_cands, daily, cfg)
    print(f"wrote {OUT.relative_to(REPO)}/: {len(sel)} period values, {len(per)} company-periods, "
          f"{len(daily)} company-days; see fundamentals_quality.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
