#!/usr/bin/env python3
"""
Roadmap step 3: margins and earnings. First models each producer's reported earnings from
input prices (inputs -> spread -> earnings) and tests the model out of sample against
naive baselines; then asks whether the market absorbs spread-implied earnings with a delay.

US producers (NUE, STLD, CLF), quarterly. Settings in configs/margins.yaml.

Target. y = single-quarter EBITDA (operating income + D&A, as first reported) divided by
the average revenue of the four previous quarters. Implied EBITDA = forecast x that average.

Inputs. Each producer has a price leg and a cost leg per model ("fut": CME HRC; "ppi": US
steel PPI; cost: US scrap PPI for the scrap-based mills, Dalian coke for CLF). Each is
averaged over the producer's own fiscal period (from the day after the previous period
end to the period end; Nucor's quarters end on Saturdays), shifted back by 0, 1 or 2
months. At a forecast date only what was known then is used: daily prices dated before
it, monthly PPIs published by then (45 days after the 1st of the month); the unknown rest
of a period takes the last known value.

Model forms. levels: y = a + b1 price + b2 cost (robust Huber fit). changes:
y_t - y_t-1 = b1 dprice + b2 dcost (no intercept, so with zero slopes it is "same as last
quarter"). combo: the mean of the two forecasts. The lag is chosen inside each training
window (lowest in-sample mean absolute residual).

No look-ahead. A forecast made on date d is fitted only on quarters whose results were
public by d: the results date is the earnings release (the first 8-K under Item 2.02
filed after the period end, from data/raw/fundamentals/edgar_filings.csv; releases EDGAR
tags otherwise are listed in release_overrides in the config) or, if there is none, the
10-Q/10-K filing date. Values are as first reported.

Earnings test. Two forecast dates per quarter: the period end (all of the quarter's
prices known) and the previous quarter's release (about a month into the quarter, what
the returns test uses). Expanding window, at least min_train quarters. Baselines: last
quarter (rw), the same quarter a year earlier (srw), AR(1). Out-of-sample R-squared
against each, ratio of mean absolute errors, Diebold-Mariano test (one-sided, model
better, small-sample correction).

Returns tests (log return in excess of beta x S&P 500, beta from the 252 trading days
before the forecast date; day 0 = first trading day on or after the release):
  H2 (primary): at release t, the implied change in EBITDA for quarter t+1 (forecast at
     the release minus reported quarter t), as a share of market cap, against the return
     from day +2 to 2 trading days before the next release (at most 63 days).
  H1: at the end of quarter t, implied EBITDA for t minus reported t-1, against the
     return from the next trading day to day +1 of release t.
  H3: at release t, reported minus implied (forecast at the period end) for t, against
     the same window as H2.
Pooled regression, errors clustered by calendar quarter (the producers report in the
same weeks), Spearman rank correlation, Benjamini-Hochberg across all returns tests.

Writes data/processed/margins/ (git-ignored, rebuilt each run):
  periods.csv            per producer and quarter: dates, revenue, EBITDA, target, release
                         date and its source, period-average inputs at each lag (all known)
  events.csv             release dates found, with the 10-Q/10-K date and the gap in days
  insample_fit.csv       full-sample fits per producer, model, form and lag (descriptive)
  downweighted.csv       quarters the full-sample robust fit gives a weight below 0.5
  earnings_oos.csv       every out-of-sample forecast with its baselines, lag and fit size
  earnings_oos_summary.csv  accuracy against the baselines, per producer and pooled
  returns_events.csv     per release: signals (H1-H3), windows and excess returns
  returns_tests.csv      the returns regressions, with corrected p-values
  summary.md, errors.txt, oos_<ticker>.png (with matplotlib)

numpy, pandas, scipy and pyyaml only (matplotlib optional).

Usage (from the repo root):
  python3 scripts/analysis/margins_earnings.py
"""
import sys
import traceback
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
FUND = REPO / "data" / "processed" / "fundamentals"
OUT = REPO / "data" / "processed" / "margins"
CONFIG = REPO / "configs" / "margins.yaml"

FORMS = ("levels", "changes", "combo")
BASELINES = ("rw", "srw", "ar1")
FALLBACK_KNOWN_DAYS = 90          # results date assumed when no release or filing date exists

errors = []


def step(name, fn, *args):
    try:
        out = fn(*args)
        print(f"ok    {name}")
        return out
    except Exception:  # noqa: BLE001
        msg = traceback.format_exc()
        errors.append(f"## {name}\n\n{msg}")
        print(f"FAIL  {name} (see errors.txt)", file=sys.stderr)
        return None


# ---------------------------------------------------------------- raw data

def latest(path, key):
    df = pd.read_csv(path, dtype=str)
    df = df.sort_values("retrieved_at").drop_duplicates(key, keep="last")
    return df


def load_series(path, names):
    df = latest(path, ["date", "series"])
    df = df[df.series.isin(names)]
    out = {}
    for n, g in df.groupby("series"):
        s = pd.Series(pd.to_numeric(g.value, errors="coerce").values,
                      index=pd.to_datetime(g.date).values.astype("datetime64[D]")).dropna().sort_index()
        out[n] = s
    return out


class DailyInput:
    """Daily prices. avg(a, b, cutoff): mean over [a, b] of values dated before cutoff;
    weekdays after the last known value take that value."""

    def __init__(self, s, scale):
        self.d = s.index.values.astype("datetime64[D]")
        self.v = s.values.astype(float) * scale
        self.first = self.d[0] if len(self.d) else None

    def avg(self, a, b, cutoff):
        # a cutoff after the window end changes nothing: cache on the cutoff that matters
        c = min(np.datetime64(cutoff, "D"), np.datetime64(b, "D") + np.timedelta64(1, "D"))
        return self._avg(a, b, str(c))

    @lru_cache(maxsize=None)
    def _avg(self, a, b, cutoff):
        a, b, c = np.datetime64(a, "D"), np.datetime64(b, "D"), np.datetime64(cutoff, "D")
        if self.first is None or a < self.first - np.timedelta64(10, "D"):
            return np.nan                              # series not started yet
        hi = min(b, c - np.timedelta64(1, "D"))
        i0 = np.searchsorted(self.d, a, "left")
        i1 = np.searchsorted(self.d, hi, "right") if hi >= a else i0
        known = self.v[i0:i1]
        n_unk = int(np.busday_count(max(a, c), b + np.timedelta64(1, "D"))) if c <= b else 0
        if hi >= a:
            expected = int(np.busday_count(a, hi + np.timedelta64(1, "D")))
            if expected > 5 and len(known) < 0.5 * expected:
                return np.nan                          # a gap in the data, not a fill
        if n_unk:
            j = np.searchsorted(self.d, c, "left") - 1
            if j < 0:
                return np.nan
            return (known.sum() + n_unk * self.v[j]) / (len(known) + n_unk)
        return known.mean() if len(known) else np.nan


class MonthlyInput:
    """Monthly index dated the 1st, published lag_days later. Day-weighted average over [a, b];
    a month not yet published by cutoff takes the latest published value."""

    def __init__(self, s, scale, lag_days):
        self.m = s.index.values.astype("datetime64[D]")
        self.v = s.values.astype(float) * scale
        self.lag = int(lag_days)
        self.pub = self.m + np.timedelta64(self.lag, "D")

    def avg(self, a, b, cutoff):
        # once the window's last month is published, a later cutoff changes nothing
        mb = np.datetime64(pd.Timestamp(b).replace(day=1).date(), "D")
        c = min(np.datetime64(cutoff, "D"), mb + np.timedelta64(int(self.lag), "D") + np.timedelta64(1, "D"))
        return self._avg(a, b, str(c))

    @lru_cache(maxsize=None)
    def _avg(self, a, b, cutoff):
        a, b, c = pd.Timestamp(a), pd.Timestamp(b), np.datetime64(cutoff, "D")
        if not len(self.m) or np.datetime64(a.replace(day=1), "D") < self.m[0]:
            return np.nan
        published = self.pub < c
        if not published.any():
            return np.nan
        last_pub = np.where(published)[0].max()
        total, days = 0.0, 0
        m = a.replace(day=1)
        while m <= b:
            m_end = m + pd.offsets.MonthEnd(0)
            n = (min(b, m_end) - max(a, m)).days + 1
            md = np.datetime64(m, "D")
            k = np.searchsorted(self.m, md)
            if k < len(self.m) and self.m[k] == md and published[k]:
                val = self.v[k]
            else:
                val = self.v[last_pub]
            total += n * val
            days += n
            m = m + pd.offsets.MonthBegin(1)
        return total / days if days else np.nan


def build_inputs(cfg):
    raw_names = [d["raw"] for d in cfg["inputs"].values()]
    series = load_series(RAW / "inputs" / "inputs_daily.csv", raw_names)
    inputs, coverage = {}, []
    for name, d in cfg["inputs"].items():
        s = series.get(d["raw"], pd.Series(dtype=float))
        if d["freq"] == "daily":
            inputs[name] = DailyInput(s, d["scale"])
        else:
            inputs[name] = MonthlyInput(s, d["scale"], d["lag_days"])
        coverage.append({"input": name, "raw": d["raw"], "first": str(s.index.min())[:10] if len(s) else "",
                         "last": str(s.index.max())[:10] if len(s) else "", "values": len(s), "unit": d["unit"]})
    return inputs, pd.DataFrame(coverage)


# ---------------------------------------------------------------- periods and events

def release_dates(tickers, window_days):
    """Earliest 8-K under Item 2.02 filed after each period end, from the filing list."""
    path = RAW / "fundamentals" / "edgar_filings.csv"
    if not path.exists():
        return None
    f = latest(path, ["ticker", "accn"])
    all_8k = f[f.form == "8-K"].copy()
    all_8k["date"] = pd.to_datetime(all_8k.date)
    f = f[(f.form == "8-K") & f["items"].fillna("").str.split(",").apply(lambda x: "2.02" in [i.strip() for i in x])]
    f = f[f.ticker.isin(tickers)].copy()
    f["date"] = pd.to_datetime(f.date)
    return f[["ticker", "date", "accn", "acceptance_datetime"]].sort_values(["ticker", "date"]), all_8k


def build_periods(cfg):
    p = pd.read_csv(FUND / "fundamentals_periods.csv", parse_dates=["period_end", "report_date"])
    found_rel = release_dates(list(cfg["producers"]), cfg["returns"]["event_window"])
    rel, all_8k = found_rel if found_rel is not None else (None, None)
    overrides = {}
    for o in cfg.get("release_overrides") or []:
        if all_8k is None:
            break
        m = all_8k[(all_8k.ticker == o["ticker"]) & (all_8k.accn == o["accn"])]
        if len(m):
            overrides[(o["ticker"], pd.Timestamp(o["period_end"]))] = m.date.iloc[0]
        else:
            print(f"WARN  release override {o['ticker']} {o['period_end']}: accession {o['accn']} not in the filing list")
    win = pd.Timedelta(days=cfg["returns"]["event_window"])
    out = []
    for t, pc in cfg["producers"].items():
        g = p[(p.ticker == t) & (p.single_months == 3)].sort_values("period_end").reset_index(drop=True)
        g = g[["ticker", "period_end", "report_date", "revenue_single", "operating_income_single",
               "d_and_a_single"]].rename(columns={"revenue_single": "revenue"})
        g["ebitda"] = g.operating_income_single + g.d_and_a_single
        ends = g.period_end.tolist()
        prev = [-1]
        for i in range(1, len(g)):
            gap = (ends[i] - ends[i - 1]).days
            prev.append(i - 1 if 84 <= gap <= 100 else -1)
        g["prev"] = prev
        g["start"] = [ends[i - 1] + pd.Timedelta(days=1) if prev[i] >= 0
                      else ends[i] - pd.DateOffset(months=3) + pd.Timedelta(days=1) for i in range(len(g))]
        denom, seas = [], []
        for i in range(len(g)):
            chain, j = [], i
            for _ in range(4):
                j = prev[j] if j >= 0 else -1
                chain.append(j)
            ok = all(c >= 0 for c in chain)
            denom.append(g.revenue.iloc[chain].mean() if ok and g.revenue.iloc[chain].notna().all() else np.nan)
            seas.append(chain[3] if ok else -1)
        g["denom"] = denom
        g["seasonal"] = seas
        g["y"] = g.ebitda / g.denom
        g["in_sample"] = g.period_end >= pd.Timestamp(pc["first_period"])
        g.loc[~g.in_sample, "y"] = np.nan
        # release date: earliest Item 2.02 8-K in (period end, min(10-Q/10-K date, period end + window)]
        ev, src = [], []
        for _, r in g.iterrows():
            found, how = None, "8-K item 2.02"
            if (t, r.period_end) in overrides:
                found, how = overrides[(t, r.period_end)], "8-K override (configs/margins.yaml)"
            elif rel is not None:
                hi = r.period_end + win
                if pd.notna(r.report_date):
                    hi = min(hi, r.report_date)
                c = rel[(rel.ticker == t) & (rel.date > r.period_end) & (rel.date <= hi)]
                if len(c):
                    found = c.date.iloc[0]
            if found is not None:
                ev.append(found)
                src.append(how)
            elif pd.notna(r.report_date):
                ev.append(r.report_date)
                src.append("10-Q/10-K filing")
            else:
                ev.append(pd.NaT)
                src.append("none")
        g["event_date"] = ev
        g["event_source"] = src
        g["known_date"] = g.event_date.fillna(g.period_end + pd.Timedelta(days=FALLBACK_KNOWN_DAYS))
        out.append(g)
    return pd.concat(out, ignore_index=True)


# ---------------------------------------------------------------- features and fits

def window(row, lag):
    a = (pd.Timestamp(row.start) - pd.DateOffset(months=lag)).date()
    b = (pd.Timestamp(row.period_end) - pd.DateOffset(months=lag)).date()
    return a, b


def features(inputs, legs, row, lag, cutoff):
    a, b = window(row, lag)
    c = np.datetime64(pd.Timestamp(cutoff).date(), "D")
    return np.array([inputs[k].avg(str(a), str(b), str(c)) for k in legs])


def huber(X, y, c):
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    w = np.ones(len(y))
    for _ in range(50):
        r = y - X @ beta
        s = np.median(np.abs(r - np.median(r))) / 0.6745
        if not np.isfinite(s) or s < 1e-12:
            break
        u = np.abs(r / s)
        w = np.where(u <= c, 1.0, c / np.maximum(u, 1e-12))
        sw = np.sqrt(w)
        new = np.linalg.lstsq(X * sw[:, None], y * sw, rcond=None)[0]
        if np.max(np.abs(new - beta)) < 1e-10:
            beta = new
            break
        beta = new
    return beta, w


def fit_form(form, train, X, Xprev, yprev, hc):
    """train: target y; X features; for changes, Xprev/yprev of the previous quarter."""
    if form == "levels":
        A = np.column_stack([np.ones(len(train)), X])
        beta, w = huber(A, train, hc)
        resid = train - A @ beta
    else:
        dX, dy = X - Xprev, train - yprev
        beta, w = huber(dX, dy, hc)
        resid = dy - dX @ beta
    return beta, w, float(np.mean(np.abs(resid)))


def predict(form, beta, x, xprev, yprev):
    if form == "levels":
        return float(beta[0] + x @ beta[1:])
    return float(yprev + (x - xprev) @ beta)


class Producer:
    def __init__(self, t, g, inputs, cfg):
        self.t, self.g, self.inputs, self.cfg = t, g.reset_index(drop=True), inputs, cfg
        self.pc = cfg["producers"][t]
        self.min_train = int(self.pc.get("min_train", cfg["min_train"]))

    def forecast(self, i, model, results_by, inputs_cutoff):
        """Forecast y for row i using results known by `results_by`, prices before `inputs_cutoff`."""
        legs = self.pc["models"][model]
        g, hc = self.g, self.cfg["huber_c"]
        target = g.iloc[i]
        out = {"ticker": self.t, "period_end": target.period_end, "model": model,
               "results_by": pd.Timestamp(results_by), "y": target.y}
        trn = [j for j in range(i) if g.known_date.iloc[j] <= results_by and np.isfinite(g.y.iloc[j])]
        ip = g.prev.iloc[i]
        prev_known = ip >= 0 and g.known_date.iloc[ip] <= results_by and np.isfinite(g.y.iloc[ip])
        yprev = g.y.iloc[ip] if prev_known else np.nan
        # baselines
        out["rw"] = yprev
        js = g.seasonal.iloc[i]
        out["srw"] = g.y.iloc[js] if js >= 0 and g.known_date.iloc[js] <= results_by else np.nan
        pairs = [(g.y.iloc[g.prev.iloc[j]], g.y.iloc[j]) for j in trn
                 if g.prev.iloc[j] >= 0 and g.prev.iloc[j] in trn]
        if len(pairs) >= self.min_train and prev_known:
            P = np.array(pairs)
            b = np.linalg.lstsq(np.column_stack([np.ones(len(P)), P[:, 0]]), P[:, 1], rcond=None)[0]
            out["ar1"] = b[0] + b[1] * yprev
        else:
            out["ar1"] = np.nan
        preds = {}
        for form in ("levels", "changes"):
            best = None
            for lag in self.cfg["lags_months"]:
                rows, Xs, Xp, yp = [], [], [], []
                for j in trn:
                    x = features(self.inputs, legs, g.iloc[j], lag, inputs_cutoff)
                    if not np.all(np.isfinite(x)):
                        continue
                    if form == "changes":
                        jp = g.prev.iloc[j]
                        if jp < 0 or jp not in trn:
                            continue
                        xp = features(self.inputs, legs, g.iloc[jp], lag, inputs_cutoff)
                        if not np.all(np.isfinite(xp)):
                            continue
                        Xp.append(xp)
                        yp.append(g.y.iloc[jp])
                    rows.append(j)
                    Xs.append(x)
                if len(rows) < self.min_train:
                    continue
                X = np.array(Xs)
                beta, w, mae = fit_form(form, g.y.iloc[rows].values, X,
                                        np.array(Xp) if Xp else None, np.array(yp) if yp else None, hc)
                x = features(self.inputs, legs, target, lag, inputs_cutoff)
                xp = features(self.inputs, legs, g.iloc[ip], lag, inputs_cutoff) if ip >= 0 else np.full(len(legs), np.nan)
                if not np.all(np.isfinite(x)) or (form == "changes" and (not prev_known or not np.all(np.isfinite(xp)))):
                    continue
                if best is None or mae < best[0]:
                    best = (mae, lag, len(rows), predict(form, beta, x, xp, yprev), beta)
            if best is not None:
                preds[form] = best[3]
                out[f"{form}_lag"] = best[1]
                out[f"{form}_n_train"] = best[2]
                out[f"{form}_b_price"] = best[4][-2]
                out[f"{form}_b_cost"] = best[4][-1]
            else:
                preds[form] = np.nan
        out["levels"] = preds["levels"]
        out["changes"] = preds["changes"]
        out["combo"] = np.nanmean([preds["levels"], preds["changes"]]) \
            if np.isfinite(preds["levels"]) and np.isfinite(preds["changes"]) else np.nan
        return out


def period_table(producers, cfg):
    rows = []
    for P in producers.values():
        for _, r in P.g.iterrows():
            d = {c: r[c] for c in ["ticker", "period_end", "start", "report_date", "event_date", "event_source",
                                   "known_date", "revenue", "operating_income_single", "d_and_a_single",
                                   "ebitda", "denom", "y", "in_sample"]}
            for k in cfg["inputs"]:
                for lag in cfg["lags_months"]:
                    a, b = window(r, lag)
                    d[f"{k}_L{lag}"] = P.inputs[k].avg(str(a), str(b), "2100-01-01")
            rows.append(d)
    return pd.DataFrame(rows)


def insample(producers, cfg):
    """Full-sample fits (all information), descriptive only."""
    fits, down = [], []
    hc = cfg["huber_c"]
    for P in producers.values():
        g = P.g
        for model, legs in P.pc["models"].items():
            for lag in cfg["lags_months"]:
                X, y, idx = [], [], []
                for j in range(len(g)):
                    x = features(P.inputs, legs, g.iloc[j], lag, "2100-01-01")
                    if np.isfinite(g.y.iloc[j]) and np.all(np.isfinite(x)):
                        X.append(x)
                        y.append(g.y.iloc[j])
                        idx.append(j)
                if len(y) < 8:
                    continue
                X, y = np.array(X), np.array(y)
                A = np.column_stack([np.ones(len(y)), X])
                beta, w = huber(A, y, hc)
                ols = np.linalg.lstsq(A, y, rcond=None)[0]
                r2 = 1 - np.sum((y - A @ ols) ** 2) / np.sum((y - y.mean()) ** 2)
                fits.append({"ticker": P.t, "model": model, "form": "levels", "lag": lag, "n": len(y),
                             "first": g.period_end.iloc[idx[0]].date(), "last": g.period_end.iloc[idx[-1]].date(),
                             "r2_ols": r2, "b_price": beta[1], "b_cost": beta[2],
                             "price_leg": legs[0], "cost_leg": legs[1],
                             "mae": float(np.mean(np.abs(y - A @ beta)))})
                if model == cfg["primary"]["model"] and lag == 1:
                    for k, j in enumerate(idx):
                        if w[k] < 0.5:
                            down.append({"ticker": P.t, "period_end": g.period_end.iloc[j].date(), "y": y[k],
                                         "fitted": float(A[k] @ beta), "weight": w[k]})
                # changes form, all information
                Xc, yc = [], []
                for k, j in enumerate(idx):
                    jp = g.prev.iloc[j]
                    if jp >= 0 and jp in idx:
                        kp = idx.index(jp)
                        Xc.append(X[k] - X[kp])
                        yc.append(y[k] - y[kp])
                if len(yc) >= 8:
                    Xc, yc = np.array(Xc), np.array(yc)
                    bc, _ = huber(Xc, yc, hc)
                    r2c = 1 - np.sum((yc - Xc @ bc) ** 2) / np.sum((yc - yc.mean()) ** 2)
                    fits.append({"ticker": P.t, "model": model, "form": "changes", "lag": lag, "n": len(yc),
                                 "first": "", "last": "", "r2_ols": r2c, "b_price": bc[0], "b_cost": bc[1],
                                 "price_leg": legs[0], "cost_leg": legs[1],
                                 "mae": float(np.mean(np.abs(yc - Xc @ bc)))})
    return pd.DataFrame(fits), pd.DataFrame(down)


# ---------------------------------------------------------------- earnings out of sample

def earnings_oos(producers, cfg):
    rows = []
    for P in producers.values():
        g = P.g
        for i in range(len(g)):
            if not np.isfinite(g.y.iloc[i]):
                continue
            end = g.period_end.iloc[i]
            for model in P.pc["models"]:
                # (a) at the period end: results public by then, prices through the period end
                r = P.forecast(i, model, end, end + pd.Timedelta(days=1))
                r["origin"] = "period_end"
                rows.append(r)
                # (b) at the previous quarter's release (what H2 uses)
                ip = g.prev.iloc[i]
                if ip >= 0 and pd.notna(g.event_date.iloc[ip]):
                    tau = g.event_date.iloc[ip]
                    r = P.forecast(i, model, tau, tau)
                    r["origin"] = "prev_release"
                    rows.append(r)
    df = pd.DataFrame(rows)
    return df


def dm_test(e_m, e_b):
    """Diebold-Mariano on squared errors, h = 1, Harvey-Leybourne-Newbold correction.
    One-sided p-value for 'model more accurate'."""
    d = e_m ** 2 - e_b ** 2
    n = len(d)
    if n < 5 or np.var(d) == 0:
        return np.nan, np.nan
    dm = d.mean() / np.sqrt(np.var(d) / n)
    dm *= np.sqrt((n - 1) / n)
    return dm, stats.t.cdf(dm, n - 1)


def oos_summary(df, producers):
    out = []
    groups = [(t, df[df.ticker == t]) for t in producers]
    groups.append(("NUE+STLD", df[df.ticker.isin(["NUE", "STLD"])]))
    groups.append(("all", df))
    for label, d0 in groups:
        for (origin, model), d in d0.groupby(["origin", "model"]):
            for form in FORMS:
                ok = d[np.isfinite(d[form]) & np.isfinite(d.y) & np.isfinite(d.rw) & np.isfinite(d.srw) & np.isfinite(d.ar1)]
                if len(ok) < 5:
                    continue
                e = ok.y - ok[form]
                row = {"ticker": label, "origin": origin, "model": model, "form": form, "n": len(ok),
                       "first": ok.period_end.min().date(), "last": ok.period_end.max().date(),
                       "rmse": np.sqrt(np.mean(e ** 2)), "mae": np.mean(np.abs(e))}
                for b in BASELINES:
                    eb = ok.y - ok[b]
                    row[f"r2_vs_{b}"] = 1 - np.sum(e ** 2) / np.sum(eb ** 2)
                    row[f"mae_ratio_{b}"] = np.mean(np.abs(e)) / np.mean(np.abs(eb))
                    row[f"dm_{b}"], row[f"dm_p_{b}"] = dm_test(e.values, eb.values)
                out.append(row)
    return pd.DataFrame(out)


# ---------------------------------------------------------------- returns

def load_returns(tickers, market):
    s = latest(RAW / "prices" / "shares_daily.csv", ["date", "ticker"])
    s = s[s.ticker.isin(tickers)].copy()
    s["date"] = pd.to_datetime(s.date)
    s["adj_close"] = pd.to_numeric(s.adj_close, errors="coerce")
    f = latest(RAW / "factors" / "factors_daily.csv", ["date", "series"])
    f = f[f.series == market].copy()
    m = pd.Series(pd.to_numeric(f.value, errors="coerce").values, index=pd.to_datetime(f.date)).sort_index().dropna()
    mret = np.log(m).diff()
    out = {}
    for t, g in s.groupby("ticker"):
        px = g.set_index("date").adj_close.sort_index().dropna()
        px = px[px > 0]
        r = np.log(px).diff().dropna()
        df = pd.DataFrame({"r": r, "m": mret.reindex(r.index)}).dropna()
        out[t] = df
    return out


def mcap_lookup():
    d = pd.read_csv(FUND / "fundamentals_daily.csv", usecols=["date", "ticker", "market_cap"], parse_dates=["date"])
    return {t: g.set_index("date").market_cap.sort_index().dropna() for t, g in d.groupby("ticker")}


def asof(series, when):
    s = series[series.index < pd.Timestamp(when)]
    return s.iloc[-1] if len(s) else np.nan


def excess(df, i0, i1, form_pos, cfg):
    """Sum of r - beta m over positions [i0, i1]; beta from the window before form_pos."""
    lo = max(0, form_pos - cfg["beta_days"])
    w = df.iloc[lo:form_pos]
    if len(w) < cfg["beta_min_days"] or i1 < i0 or i0 < 0 or i1 >= len(df):
        return np.nan, np.nan
    beta = np.cov(w.r, w.m)[0, 1] / np.var(w.m, ddof=1)
    seg = df.iloc[i0:i1 + 1]
    return float(seg.r.sum() - beta * seg.m.sum()), beta


def returns_events(producers, fc, cfg):
    rc = cfg["returns"]
    rets = load_returns(list(producers), "idx_us_sp500")
    caps = mcap_lookup()
    rows = []
    for P in producers.values():
        g, t = P.g, P.t
        df = rets.get(t)
        if df is None or not len(df):
            continue
        dates = df.index
        f_t = fc[fc.ticker == t]
        for i in range(len(g)):
            ev = g.event_date.iloc[i]
            if pd.isna(ev) or not np.isfinite(g.y.iloc[i]) or ev < dates[0] + pd.Timedelta(days=400):
                continue
            day0 = dates.searchsorted(ev)                       # first trading day on or after the release
            if day0 >= len(dates):
                continue
            # next release (next quarter)
            nxt = [j for j in range(i + 1, len(g)) if g.prev.iloc[j] == i]
            nday0 = None
            if nxt and pd.notna(g.event_date.iloc[nxt[0]]):
                nday0 = dates.searchsorted(g.event_date.iloc[nxt[0]])
            end = day0 + rc["drift_max_days"]
            if nday0 is not None:
                end = min(end, nday0 - 2)
            end = min(end, len(dates) - 1)
            r = {"ticker": t, "period_end": g.period_end.iloc[i].date(), "event_date": ev.date(),
                 "event_source": g.event_source.iloc[i], "day0": dates[day0].date()}
            d_ok = end - (day0 + 2) + 1 >= rc["drift_min_days"] and (nday0 is not None or end - day0 >= rc["drift_max_days"])
            if d_ok:
                r["drift_ret"], r["drift_beta"] = excess(df, day0 + 2, end, day0, rc)
                r["drift_days"] = end - (day0 + 2) + 1
            cap_ev = asof(caps.get(t, pd.Series(dtype=float)), ev)
            r["mcap_event"] = cap_ev
            # H2: implied t+1 at the release minus reported t
            if nxt:
                j = nxt[0]
                for model in P.pc["models"]:
                    sel = f_t[(f_t.origin == "prev_release") & (f_t.model == model) &
                              (f_t.period_end == g.period_end.iloc[j])]
                    if len(sel):
                        s0 = sel.iloc[0]
                        for form in FORMS:
                            r[f"H2_{model}_{form}"] = 100 * (s0[form] * g.denom.iloc[j] - g.ebitda.iloc[i]) / cap_ev
            # H3: reported t minus implied t (forecast at the period end)
            for model in P.pc["models"]:
                sel = f_t[(f_t.origin == "period_end") & (f_t.model == model) & (f_t.period_end == g.period_end.iloc[i])]
                if len(sel):
                    s0 = sel.iloc[0]
                    for form in FORMS:
                        r[f"H3_{model}_{form}"] = 100 * (g.ebitda.iloc[i] - s0[form] * g.denom.iloc[i]) / cap_ev
            # H1: at the period end, implied t minus reported t-1; return to day +1 of the release
            ip = g.prev.iloc[i]
            pe = g.period_end.iloc[i]
            start = dates.searchsorted(pe + pd.Timedelta(days=1))
            if ip >= 0 and np.isfinite(g.ebitda.iloc[ip]) and start < day0 + 1 < len(dates):
                r["h1_ret"], _ = excess(df, start, day0 + 1, start, rc)
                r["h1_days"] = day0 + 1 - start + 1
                cap_pe = asof(caps.get(t, pd.Series(dtype=float)), pe + pd.Timedelta(days=1))
                for model in P.pc["models"]:
                    sel = f_t[(f_t.origin == "period_end") & (f_t.model == model) & (f_t.period_end == pe)]
                    if len(sel):
                        s0 = sel.iloc[0]
                        for form in FORMS:
                            r[f"H1_{model}_{form}"] = 100 * (s0[form] * g.denom.iloc[i] - g.ebitda.iloc[ip]) / cap_pe
            # announcement reaction, descriptive
            if day0 >= 1 and day0 + 1 < len(dates):
                r["ann_ret"], _ = excess(df, day0 - 1, day0 + 1, day0 - 1, rc)
            rows.append(r)
    return pd.DataFrame(rows)


def cluster_ols(y, x, groups):
    X = np.column_stack([np.ones(len(y)), x])
    XtX_inv = np.linalg.inv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b
    meat = np.zeros((2, 2))
    G = 0
    for gval in np.unique(groups):
        m = groups == gval
        s = X[m].T @ e[m]
        meat += np.outer(s, s)
        G += 1
    n, k = X.shape
    V = XtX_inv @ meat @ XtX_inv * (G / (G - 1)) * ((n - 1) / (n - k))
    se = np.sqrt(V[1, 1])
    tstat = b[1] / se
    p = 2 * stats.t.sf(abs(tstat), G - 1)
    return b[1], se, tstat, p, G


def bh(p):
    p = np.asarray(p, dtype=float)
    out = np.full(len(p), np.nan)
    ok = np.isfinite(p)
    q = p[ok]
    if not len(q):
        return out
    order = np.argsort(q)
    ranked = q[order] * len(q) / (np.arange(len(q)) + 1)
    adj = np.minimum.accumulate(ranked[::-1])[::-1]
    res = np.empty(len(q))
    res[order] = np.minimum(adj, 1)
    out[ok] = res
    return out


def returns_tests(ev, cfg):
    prim = f"{cfg['primary']['model']}_{cfg['primary']['form']}"
    specs = []
    for h, ret in (("H2", "drift_ret"), ("H1", "h1_ret"), ("H3", "drift_ret")):
        for v in (prim, "fut_levels", "fut_changes", "ppi_combo"):
            specs.append((h, v, ret, "all US"))
    specs.append(("H2", prim, "drift_ret", "NUE+STLD"))
    specs.append(("H3", prim, "ann_ret", "all US (announcement days -1..+1, descriptive)"))
    out = []
    for h, v, ret, sample in specs:
        col = f"{h}_{v}"
        if col not in ev or ret not in ev:
            continue
        d = ev[np.isfinite(ev[col]) & np.isfinite(ev[ret])].copy()
        if sample == "NUE+STLD":
            d = d[d.ticker.isin(["NUE", "STLD"])]
        if len(d) < 10:
            continue
        q = pd.to_datetime(d.period_end).dt.to_period("Q").astype(str).values
        b, se, tstat, p, G = cluster_ols(d[ret].values, d[col].values, q)
        rho, prho = stats.spearmanr(d[col], d[ret])
        hit = np.mean(np.sign(d[col]) == np.sign(d[ret]))
        pos, neg = d[d[col] > 0][ret].mean(), d[d[col] <= 0][ret].mean()
        out.append({"hypothesis": h, "signal": v, "sample": sample, "return": ret, "primary": (v == prim and sample == "all US" and h == "H2"),
                    "n": len(d), "clusters": G, "first": d.period_end.min(), "last": d.period_end.max(),
                    "slope": b, "se": se, "t": tstat, "p": p, "spearman": rho, "spearman_p": prho,
                    "hit_rate": hit, "mean_ret_signal_pos": pos, "mean_ret_signal_neg": neg,
                    "signal_sd": d[col].std(), "in_family": "descriptive" not in sample})
    df = pd.DataFrame(out)
    if len(df):
        fam = df.in_family.values
        df["p_bh"] = np.nan
        df.loc[fam, "p_bh"] = bh(df.loc[fam, "p"].values)
    return df


# ---------------------------------------------------------------- report

def fmt(x, nd=3):
    try:
        return "" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:.{nd}f}"
    except (TypeError, ValueError):
        return str(x)


def md_table(df, cols, nd=3):
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(fmt(r[c], nd) if isinstance(r[c], (float, np.floating)) else str(r[c])
                                        for c in cols) + " |")
    return "\n".join(lines)


def write_summary(coverage, periods, fits, summ, tests, ev):
    L = ["# Margins and earnings (roadmap step 3)", "",
         "Generated by `scripts/analysis/margins_earnings.py`. Settings: `configs/margins.yaml`.", "",
         "Target: single-quarter EBITDA over the average revenue of the four previous quarters, as first reported.", ""]
    L += ["## Inputs", "", md_table(coverage, ["input", "raw", "first", "last", "values", "unit"]), ""]
    if periods is not None:
        p = periods[periods.in_sample & periods.y.notna()]
        cnt = p.groupby("ticker").agg(quarters=("y", "size"), first=("period_end", "min"), last=("period_end", "max"),
                                      y_mean=("y", "mean"), y_min=("y", "min"), y_max=("y", "max")).reset_index()
        src = periods[periods.in_sample].groupby(["ticker", "event_source"]).size().unstack(fill_value=0).reset_index()
        L += ["## Quarters and release dates", "", md_table(cnt, list(cnt.columns)), "",
              md_table(src, list(src.columns)), ""]
    if fits is not None and len(fits):
        L += ["## In-sample fits (all information, descriptive)", "",
              "b_price: change in y per unit of the price leg (USD/t for HRC, index point for the PPI); b_cost likewise.", "",
              md_table(fits, ["ticker", "model", "form", "lag", "n", "r2_ols", "b_price", "b_cost", "mae"], 4), ""]
    if summ is not None and len(summ):
        s = summ[summ.form.isin(FORMS)]
        L += ["## Earnings out of sample", "",
              "r2_vs_x = 1 - SSE(model)/SSE(baseline); dm_p_x = one-sided Diebold-Mariano p-value, model better.", ""]
        for origin in ("period_end", "prev_release"):
            t = s[s.origin == origin]
            L += [f"### Forecast at {'the period end' if origin == 'period_end' else 'the previous release'}", "",
                  md_table(t, ["ticker", "model", "form", "n", "first", "last", "mae", "r2_vs_rw", "dm_p_rw",
                               "r2_vs_srw", "r2_vs_ar1", "mae_ratio_rw"]), ""]
    if tests is not None and len(tests):
        L += ["## Returns after results", "",
              "Slope: excess log return per percentage point of market cap of the signal. Errors clustered by calendar quarter. p_bh: Benjamini-Hochberg across the tests in the family (not the descriptive row).", "",
              md_table(tests, ["hypothesis", "signal", "sample", "primary", "n", "clusters", "slope", "t", "p", "p_bh",
                               "spearman", "hit_rate", "signal_sd"]), ""]
    if ev is not None and len(ev):
        L += [f"Release events with returns: {len(ev)} ({', '.join(f'{k} {v}' for k, v in ev.ticker.value_counts().items())})", ""]
    if errors:
        L += ["## Errors", "", f"{len(errors)} step(s) failed: see errors.txt.", ""]
    (OUT / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def charts(fc, producers):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    for t in producers:
        d = fc[(fc.ticker == t) & (fc.origin == "period_end")]
        if not len(d):
            continue
        fig, ax = plt.subplots(figsize=(9, 4))
        for model, g in d.groupby("model"):
            ax.plot(g.period_end, g.combo, marker=".", lw=1, label=f"forecast ({model}, combo)")
        a = d.drop_duplicates("period_end")
        ax.plot(a.period_end, a.y, color="black", lw=1.5, label="reported")
        ax.plot(a.period_end, a.rw, color="grey", lw=1, ls="--", label="last quarter")
        ax.set_title(f"{t}: EBITDA over trailing sales, out of sample at the period end")
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(OUT / f"oos_{t}.png", dpi=120)
        plt.close(fig)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    inputs, coverage = build_inputs(cfg)
    coverage.to_csv(OUT / "inputs_coverage.csv", index=False)
    periods = step("periods and release dates", build_periods, cfg)
    if periods is None:
        (OUT / "errors.txt").write_text("\n\n".join(errors), encoding="utf-8")
        return 1
    producers = {t: Producer(t, g, inputs, cfg) for t, g in periods.groupby("ticker", sort=False)}
    pt = step("period table", period_table, producers, cfg)
    if pt is not None:
        pt.to_csv(OUT / "periods.csv", index=False)
        e = pt[pt.event_source != "none"][["ticker", "period_end", "event_date", "event_source", "report_date"]].copy()
        e["days_after_period_end"] = (pd.to_datetime(e.event_date) - pd.to_datetime(e.period_end)).dt.days
        e["days_before_filing"] = (pd.to_datetime(e.report_date) - pd.to_datetime(e.event_date)).dt.days
        e.to_csv(OUT / "events.csv", index=False)
    res = step("in-sample fits", insample, producers, cfg)
    fits = None
    if res is not None:
        fits, down = res
        fits.to_csv(OUT / "insample_fit.csv", index=False)
        down.to_csv(OUT / "downweighted.csv", index=False)
    fc = step("earnings forecasts out of sample", earnings_oos, producers, cfg)
    summ = tests = ev = None
    if fc is not None:
        fc.to_csv(OUT / "earnings_oos.csv", index=False)
        summ = step("earnings accuracy", oos_summary, fc, producers)
        if summ is not None:
            summ.to_csv(OUT / "earnings_oos_summary.csv", index=False)
        ev = step("returns events", returns_events, producers, fc, cfg)
        if ev is not None:
            ev.to_csv(OUT / "returns_events.csv", index=False)
            tests = step("returns tests", returns_tests, ev, cfg)
            if tests is not None:
                tests.to_csv(OUT / "returns_tests.csv", index=False)
        step("charts", charts, fc, producers)
    write_summary(coverage, pt, fits, summ, tests, ev)
    (OUT / "errors.txt").write_text("\n\n".join(errors) if errors else "none\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}/ ({len(errors)} error(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
