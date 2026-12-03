#!/usr/bin/env python3
"""
Stage 0: build the aligned return panel from raw data.

Writes (git-ignored, rebuilt each run):
  data/processed/panel_daily.csv    one row per producer and trading day
  data/processed/panel_weekly.csv   one row per producer and week (weeks end on Wednesday)
  data/processed/panel_quality.md   what was dropped, flagged and how series line up

Steps (settings in configs/panel.yaml):
  1. Latest retrieved_at per (date, key). Values retrieved before they were final
     (before the close or as-of time) are dropped as partial.
  2. Producer log returns on each producer's own trading days. No forward fill:
     a return after a holiday spans the holiday. Zero-volume rows that repeat the
     previous close are dropped as non-trading days. Extreme moves and long gaps
     are flagged, not removed.
  3. Each daily input gets an as-of time in UTC (its local fixing time, with
     daylight saving). Day-ahead power is re-dated to the day it became known.
  4. Futures roll jumps (continuous front-month series) are removed from an
     adjusted level. Power uses simple differences because prices can be negative.
  5. Input levels are taken as of each producer's close, two ways:
       overlap (<series>__ret): the move over the window that best matches the
         producer's return window. For contemporaneous correlation and betas.
       known (<series>__ret_known): only values fixed before the close. No look-ahead.
     Input returns are differences of these levels between consecutive producer
     closes, so holidays and different calendars are handled without filling.
  6. Monthly series: known lag_days after their observation date (per series).
  7. Spreads (margin proxies, configs/panel.yaml spread_series): weighted sums of raw leg
     prices, as levels (<name>__lvl overlap, <name>__lvl_known strict). No roll removal.
  8. Weekly panel from the same levels, sampled at each week's last trading day.

Usage (from the repo root):
  python3 scripts/features/build_panel.py [--config configs/panel.yaml]

Requires pandas, numpy and pyyaml (see requirements.txt).
"""
import argparse
import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
FILES = {
    "prices": RAW / "prices" / "shares_daily.csv",
    "inputs": RAW / "inputs" / "inputs_daily.csv",
    "factors": RAW / "factors" / "factors_daily.csv",
}
OUT_DIR = REPO / "data" / "processed"


# --------------------------------------------------------------------------- helpers

def latest(df, key):
    """Keep the latest retrieved_at per key (the same rule as every other reader)."""
    return df.sort_values("retrieved_at").drop_duplicates(subset=key, keep="last")


def to_utc(dates, hhmm, tz):
    """Local wall-clock time hh:mm on each date, in tz, converted to UTC."""
    h, m = (int(x) for x in hhmm.split(":"))
    local = pd.DatetimeIndex(dates) + pd.Timedelta(hours=h, minutes=m)
    return local.tz_localize(tz, ambiguous="NaT", nonexistent="shift_forward").tz_convert("UTC").as_unit("ns")


def bday_position(dates, side):
    """
    side='end':   business days left in the month after each date (last business day = 0).
    side='start': business days in the month before each date (first business day = 0).
    """
    d = pd.DatetimeIndex(dates).values.astype("datetime64[D]")
    if side == "end":
        month_end = (pd.DatetimeIndex(dates) + pd.offsets.MonthEnd(0)).values.astype("datetime64[D]")
        one = np.timedelta64(1, "D")
        return np.busday_count(d + one, month_end + one)
    month_start = pd.DatetimeIndex(dates).to_period("M").start_time.values.astype("datetime64[D]")
    return np.busday_count(month_start, d)


def detect_rolls(dates, ret, spec):
    """
    Roll jumps: larger than k x robust scale of recent non-zero moves and, unless
    side is "any", inside the roll window (business days from month end or start).
    side "any" is for contracts that switch on liquidity rather than on a date.
    """
    nonzero_abs = ret.where(ret != 0).abs()
    scale = nonzero_abs.rolling(250, min_periods=60).median().shift(1) * 1.4826
    big = ret.abs() > spec["k"] * scale
    keep = pd.to_datetime([str(x["date"]) for x in spec.get("keep") or []])
    big &= ~pd.DatetimeIndex(dates).isin(keep)          # checked real moves, never removed
    if spec["side"] == "any":
        return big
    pos = bday_position(dates, spec["side"])
    in_window = (pos >= spec["from"]) & (pos <= spec["to"])
    return pd.Series(in_window, index=ret.index) & big


# --------------------------------------------------------------------------- producers

def build_producers(cfg, prices, buffer):
    out, stats = [], {}
    for ticker, p in cfg["producers"].items():
        df = prices[prices["ticker"] == ticker].sort_values("date").copy()
        n_raw = len(df)
        n_repeat = 0
        if cfg.get("drop_zero_volume_repeats", True):
            repeat = (df["volume"] == 0) & (df["close"] == df["close"].shift(1))
            n_repeat = int(repeat.sum())
            df = df[~repeat]
        df["close_utc"] = to_utc(df["date"], p["close"], p["tz"])
        retrieved = pd.to_datetime(df["retrieved_at"], utc=True)
        partial = retrieved < df["close_utc"] + buffer
        n_partial = int(partial.sum())
        partial_dates = df.loc[partial, "date"].dt.date.astype(str).tolist()
        df = df[~partial]
        df = df[df[cfg["price_field"]].notna()]

        df["px"] = df[cfg["price_field"]].astype(float)
        df["ret"] = np.log(df["px"]).diff()
        df["gap_days"] = df["date"].diff().dt.days
        df["flag_extreme"] = (df["ret"].abs() > cfg["extreme_return"]).astype(int)
        df["flag_long_gap"] = (df["gap_days"] > cfg["max_gap_days"]).astype(int)
        for k in ("region", "currency"):
            df[k] = p[k]
        out.append(df[["date", "ticker", "region", "currency", "close_utc", "px", "volume",
                       "ret", "gap_days", "flag_extreme", "flag_long_gap"]])
        stats[ticker] = {
            "raw_rows": n_raw, "zero_volume_repeats": n_repeat, "partial": n_partial,
            "partial_dates": partial_dates, "rows": len(df),
            "first": df["date"].min().date(), "last": df["date"].max().date(),
            "extremes": [(d.date(), r) for d, r in
                         zip(df.loc[df["flag_extreme"] == 1, "date"], df.loc[df["flag_extreme"] == 1, "ret"])],
            "long_gaps": int(df["flag_long_gap"].sum()),
        }
    return pd.concat(out, ignore_index=True), stats


# --------------------------------------------------------------------------- daily inputs

def build_series(name, spec, raw, buffer):
    """Native observations of one daily series: label date, as-of time (UTC), adjusted level."""
    src = spec.get("source", name)
    df = raw[spec["file"]]
    df = df[df["series"] == src].copy()
    if df.empty:
        return None, {"missing": True}
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["value"]).sort_values("date")
    n_nonpos = 0
    if spec.get("drop_nonpositive"):
        nonpos = df["value"] <= 0
        n_nonpos = int(nonpos.sum())
        df = df[~nonpos]
    df["label"] = df["date"] + pd.Timedelta(days=spec.get("label_shift_days", 0))
    df["asof_utc"] = to_utc(df["label"], spec["asof"], spec["tz"])
    retrieved = pd.to_datetime(df["retrieved_at"], utc=True)
    partial = retrieved < df["asof_utc"] + buffer
    partial_dates = df.loc[partial, "date"].dt.date.astype(str).tolist()
    df = df[~partial].reset_index(drop=True)
    if df.empty:
        return None, {"missing": True}          # no usable values: reported, not a crash

    tr = spec["transform"]
    if tr == "log":
        if (df["value"] <= 0).any():
            raise ValueError(f"{name}: non-positive values cannot use transform 'log'")
        lvl = np.log(df["value"])
    elif tr == "log_inverse":
        lvl = -np.log(df["value"])
    elif tr == "diff":
        lvl = df["value"].astype(float)
    else:
        raise ValueError(f"{name}: unknown transform {tr}")

    ret = lvl.diff()
    jumps = pd.Series(False, index=df.index)
    if "roll" in spec:
        jumps = detect_rolls(df["date"], ret, spec["roll"]).fillna(False)
    clean = ret.where(~jumps, 0.0)
    df["lvl"] = lvl.iloc[0] + clean.fillna(0).cumsum()

    sq_total = float((ret ** 2).sum())
    stats = {
        "obs": len(df), "first": df["date"].min().date(), "last": df["date"].max().date(),
        "partial_dates": partial_dates,
        "zero_change_share": float((ret.dropna() == 0).mean()),
        "roll_jumps": [(d.date(), r) for d, r in zip(df.loc[jumps, "date"], ret[jumps])],
        "roll_share_sq": float((ret[jumps] ** 2).sum() / sq_total) if sq_total else 0.0,
        "transform": tr,
        "nonpositive_dropped": n_nonpos,
    }
    if spec.get("roll", {}).get("check_with"):
        oi = raw[spec["file"]]
        oi = oi[oi["series"] == spec["roll"]["check_with"]].copy()
        oi["v"] = pd.to_numeric(oi["value"], errors="coerce")
        oi = oi.set_index("date")["v"].sort_index()
        chg = np.log(oi).diff()
        stats["roll_check"] = {d.date(): (float(chg.get(d, np.nan))) for d in df.loc[jumps, "date"]}
    return df[["label", "asof_utc", "lvl"]], stats


def build_spread(name, spec, raw, buffer):
    """
    Native observations of a spread: sum of weight x raw value over the legs, on dates
    where every leg has a value. Level only (no transform, no roll removal). A date counts
    as partial if any leg was retrieved before the spread's as-of time.
    """
    df_all = raw[spec.get("file", "inputs")]
    merged = None
    for leg, w in spec["legs"].items():
        d = df_all[df_all["series"] == leg][["date", "value", "retrieved_at"]].copy()
        d["value"] = pd.to_numeric(d["value"], errors="coerce")
        d = d.dropna(subset=["value"])
        if d.empty:
            return None, {"missing": True, "missing_legs": [leg]}
        d = d.rename(columns={"value": f"v_{leg}", "retrieved_at": f"r_{leg}"})
        d[f"v_{leg}"] = d[f"v_{leg}"] * float(w)
        merged = d if merged is None else merged.merge(d, on="date", how="inner")
    if merged is None or merged.empty:
        return None, {"missing": True, "missing_legs": []}
    merged = merged.sort_values("date").reset_index(drop=True)
    vcols = [c for c in merged if c.startswith("v_")]
    rcols = [c for c in merged if c.startswith("r_")]
    merged["lvl"] = merged[vcols].sum(axis=1)
    retrieved = pd.concat([pd.to_datetime(merged[c], utc=True) for c in rcols], axis=1).max(axis=1)
    merged["label"] = merged["date"]
    merged["asof_utc"] = to_utc(merged["label"], spec["asof"], spec["tz"])
    partial = retrieved < merged["asof_utc"] + buffer
    partial_dates = merged.loc[partial, "date"].dt.date.astype(str).tolist()
    merged = merged[~partial].reset_index(drop=True)
    if merged.empty:
        return None, {"missing": True, "missing_legs": []}
    lvl = merged["lvl"]
    stats = {
        "obs": len(merged), "first": merged["date"].min().date(), "last": merged["date"].max().date(),
        "partial_dates": partial_dates, "unit": spec.get("unit", ""), "desc": spec.get("desc", ""),
        "median": float(lvl.median()), "min": float(lvl.min()), "max": float(lvl.max()),
        "last_value": float(lvl.iloc[-1]),
    }
    return merged[["label", "asof_utc", "lvl"]], stats


def asof_levels(prod, native, shift, max_age):
    """
    For each producer row, the series level as of the producer's close.
    shift: observations count from (as-of time - shift). shift=12h assigns each
    observation to the nearest close (overlap); shift=0 is strict (known).
    Returns level, label date of the observation used, and its age in hours.
    """
    right = native.assign(key=(native["asof_utc"] - shift).dt.as_unit("ns")).sort_values("key")
    left = prod[["close_utc"]].reset_index().sort_values("close_utc")
    left["close_utc"] = left["close_utc"].dt.as_unit("ns")
    m = pd.merge_asof(left, right, left_on="close_utc", right_on="key", direction="backward")
    m = m.set_index("index").reindex(prod.index)
    age = (m["close_utc"] - m["asof_utc"]).dt.total_seconds() / 3600
    lvl = m["lvl"].where(age <= max_age * 24)
    return lvl, m["label"], age


# --------------------------------------------------------------------------- monthly

def monthly_levels(prod, raw_inputs, name, lag_days):
    df = raw_inputs[raw_inputs["series"] == name].copy()
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["value"]).sort_values("date")
    if df.empty:
        return None, None
    df["known_utc"] = (df["date"] + pd.Timedelta(days=lag_days)).dt.tz_localize("UTC").dt.as_unit("ns")
    df["lvl"] = np.log(df["value"])
    df["mom"] = df["lvl"].diff()
    left = prod[["close_utc"]].reset_index().sort_values("close_utc")
    left["close_utc"] = left["close_utc"].dt.as_unit("ns")
    m = pd.merge_asof(left, df[["known_utc", "lvl", "mom"]].sort_values("known_utc"),
                      left_on="close_utc", right_on="known_utc", direction="backward")
    m = m.set_index("index").reindex(prod.index)
    return m["lvl"], m["mom"]


# --------------------------------------------------------------------------- weekly

def build_weekly(daily, level_cols, carry_cols, anchor):
    """Sample each producer at its last trading day of each week; returns are level differences."""
    d = daily.copy()
    d["week"] = d["date"].dt.to_period(f"W-{anchor}").dt.end_time.dt.normalize()
    rows = []
    for ticker, g in d.groupby("ticker", sort=False):
        agg = g.groupby("week").agg(n_days=("date", "size"), date=("date", "last"),
                                    flag_extreme=("flag_extreme", "max"))
        w = g.groupby("week")[["lp"] + level_cols + carry_cols].last()
        w = w.join(agg)
        w = w[w.index <= g["date"].max()]                # drop this producer's unfinished last week
        consecutive = w.index.to_series().diff().dt.days.eq(7)
        out = pd.DataFrame(index=w.index)
        out["ticker"] = ticker
        out["date"] = w["date"]
        out["n_days"] = w["n_days"]
        out["flag_extreme"] = w["flag_extreme"]
        out["ret"] = w["lp"].diff().where(consecutive)
        for c in level_cols:
            base = c[:-len("__lvl_o")] if c.endswith("__lvl_o") else c[:-len("__lvl_k")]
            col = f"{base}__ret" if c.endswith("__lvl_o") else f"{base}__ret_known"
            out[col] = w[c].diff().where(consecutive)
        for c in carry_cols:
            out[c] = w[c]
        rows.append(out.reset_index().rename(columns={"week": "week_end"}))
    return pd.concat(rows, ignore_index=True)


# --------------------------------------------------------------------------- report

def fmt_pct(x):
    return f"{x:.1%}"


def write_quality(path, cfg, p_stats, s_stats, lag_table, daily, weekly, series_names, sp_stats=None):
    L = ["# Panel quality report", "",
         f"Generated {dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()} by "
         "`scripts/features/build_panel.py` from `configs/panel.yaml`. Rebuilt each run.", "",
         f"- Daily panel: {len(daily)} rows, {daily['ticker'].nunique()} producers, "
         f"{daily['date'].min().date()} to {daily['date'].max().date()}",
         f"- Weekly panel: {len(weekly)} rows, weeks ending {cfg['weekly_anchor']}", "",
         "## Producers", "",
         "| Ticker | Raw rows | Zero-volume repeats dropped | Partial dropped | Rows used | First | Last | Extreme moves | Long gaps |",
         "|---|---|---|---|---|---|---|---|---|"]
    for t, s in p_stats.items():
        L.append(f"| {t} | {s['raw_rows']} | {s['zero_volume_repeats']} | {s['partial']} | {s['rows']} | "
                 f"{s['first']} | {s['last']} | {len(s['extremes'])} | {s['long_gaps']} |")
    L += ["", "Raw rows include restated versions; rows used are one per trading day.", "",
          f"Extreme daily moves (|log return| > {cfg['extreme_return']}), flagged not removed:", ""]
    for t, s in p_stats.items():
        if s["extremes"]:
            L.append(f"- {t}: " + ", ".join(f"{d} ({r:+.1%})" for d, r in s["extremes"]))
    partial = [(t, s["partial_dates"]) for t, s in p_stats.items() if s["partial_dates"]]
    if partial:
        L += ["", "Partial rows dropped (retrieved before the close): " +
              "; ".join(f"{t} {', '.join(d)}" for t, d in partial)]

    L += ["", "## Daily series", "",
          "| Series | Transform | Obs | First | Last | Unchanged days | Roll jumps removed | Share of squared moves removed | Partial dropped |",
          "|---|---|---|---|---|---|---|---|---|"]
    for n in series_names:
        s = s_stats[n]
        if s.get("missing"):
            L.append(f"| {n} | missing in raw data | | | | | | | |")
            continue
        L.append(f"| {n} | {s['transform']} | {s['obs']} | {s['first']} | {s['last']} | "
                 f"{fmt_pct(s['zero_change_share'])} | {len(s['roll_jumps'])} | "
                 f"{fmt_pct(s['roll_share_sq'])} | {len(s['partial_dates'])} |")
    L += ["", "Roll jumps removed (date, raw log return):", ""]
    for n in series_names:
        s = s_stats[n]
        if s.get("roll_jumps"):
            if s.get("roll_check"):
                L.append(f"- {n} (with the log change in open interest that day, which is large when the "
                         "main contract switches): " + ", ".join(
                             f"{d} ({r:+.3f}; OI {s['roll_check'].get(d, float('nan')):+.2f})" for d, r in s["roll_jumps"]))
            else:
                L.append(f"- {n}: " + ", ".join(f"{d} ({r:+.3f})" for d, r in s["roll_jumps"]))
    dropped = [(n, s_stats[n]["nonpositive_dropped"]) for n in series_names
               if s_stats[n].get("nonpositive_dropped")]
    if dropped:
        L += ["", "Non-positive values dropped (log needs positive prices): " +
              ", ".join(f"{n} {k}" for n, k in dropped)]

    L += ["", "## How the series line up", "",
          "Typical gap, in calendar days, between a producer's trading date and the label date "
          "of the input value used (median over all days). 0 = same date, 1 = previous date. "
          "Overlap is used for `__ret`, known for `__ret_known`.", "",
          "| Series | " + " | ".join(f"{t} overlap / known" for t in lag_table) + " |",
          "|---|" + "---|" * len(lag_table)]
    for n in series_names:
        if s_stats[n].get("missing"):
            continue
        cells = [f"{lag_table[t][n][0]:.0f} / {lag_table[t][n][1]:.0f}" for t in lag_table]
        L.append(f"| {n} | " + " | ".join(cells) + " |")

    L += ["", "## Missing values in the daily panel", "",
          "Share of rows with a missing value (before a series starts, or older than max_age_days).", "",
          "| Ticker | ret | " + " | ".join(series_names) + " |",
          "|---|---|" + "---|" * len(series_names)]
    for t, g in daily.groupby("ticker", sort=False):
        cells = [fmt_pct(g[f"{n}__ret"].isna().mean()) if f"{n}__ret" in g else "n/a" for n in series_names]
        L.append(f"| {t} | {fmt_pct(g['ret'].isna().mean())} | " + " | ".join(cells) + " |")

    L += ["", "## Monthly series", "",
          "| Series | Lag days |", "|---|---|"]
    for n, spec in cfg["monthly_series"].items():
        L.append(f"| {n} | {spec['lag_days']} |")

    if sp_stats:
        L += ["", "## Spreads (levels)", "",
              "Weighted sums of raw leg prices on dates where every leg has a value. Rolls are not "
              "removed, so a level can step when a leg switches contract.", "",
              "| Spread | Unit | Obs | First | Last | Median | Min | Max | Latest | Partial dropped |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for n, s in sp_stats.items():
            if s.get("missing"):
                L.append(f"| {n} | missing leg(s): {', '.join(s.get('missing_legs', [])) or 'no common dates'} "
                         "| | | | | | | | |")
                continue
            L.append(f"| {n} | {s['unit']} | {s['obs']} | {s['first']} | {s['last']} | {s['median']:.0f} | "
                     f"{s['min']:.0f} | {s['max']:.0f} | {s['last_value']:.0f} | {len(s['partial_dates'])} |")
        L += [""] + [f"- {n}: {s['desc']}" for n, s in sp_stats.items() if s.get("desc")]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Build the aligned daily and weekly return panels.")
    ap.add_argument("--config", default=str(REPO / "configs" / "panel.yaml"))
    a = ap.parse_args()
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    buffer = pd.Timedelta(minutes=cfg["partial_buffer_minutes"])
    shift = pd.Timedelta(hours=cfg["overlap_shift_hours"])

    raw = {}
    for k, path in FILES.items():
        if not path.exists():
            print(f"missing {path.relative_to(REPO)}", file=sys.stderr)
            return 1
        df = pd.read_csv(path, parse_dates=["date"])
        raw[k] = latest(df, ["date", "ticker"] if k == "prices" else ["date", "series"])
        raw[k] = raw[k][raw[k]["date"] >= cfg["start"]]

    prod, p_stats = build_producers(cfg, raw["prices"], buffer)
    prod = prod.sort_values(["ticker", "date"]).reset_index(drop=True)
    prod["lp"] = np.log(prod["px"])

    s_stats, series_names = {}, list(cfg["daily_series"])
    level_cols = []
    lag_table = {}
    rep_tickers = {}
    for t, p in cfg["producers"].items():
        rep_tickers.setdefault(p["region"] + p["tz"], t)
    rep = list(rep_tickers.values())

    for name, spec in cfg["daily_series"].items():
        native, st = build_series(name, spec, raw, buffer)
        s_stats[name] = st
        if native is None:
            print(f"WARN  {name}: not in raw data", file=sys.stderr)
            continue
        lo = pd.Series(np.nan, index=prod.index)
        lk = pd.Series(np.nan, index=prod.index)
        for t, g in prod.groupby("ticker", sort=False):
            lvl_o, lab_o, _ = asof_levels(g, native, shift, spec["max_age_days"])
            lvl_k, lab_k, _ = asof_levels(g, native, pd.Timedelta(0), spec["max_age_days"])
            lo.loc[g.index], lk.loc[g.index] = lvl_o, lvl_k
            if t in rep:
                lag_table.setdefault(t, {})[name] = (
                    (g["date"] - lab_o).dt.days.median(), (g["date"] - lab_k).dt.days.median())
        prod[f"{name}__lvl_o"], prod[f"{name}__lvl_k"] = lo, lk
        level_cols += [f"{name}__lvl_o", f"{name}__lvl_k"]

    # returns: level differences between consecutive closes of the same producer
    g = prod.groupby("ticker", sort=False)
    out_cols = {}
    for name in series_names:
        if f"{name}__lvl_o" not in prod:
            continue
        out_cols[f"{name}__lvl"] = prod[f"{name}__lvl_o"]
        out_cols[f"{name}__ret"] = g[f"{name}__lvl_o"].diff()
        out_cols[f"{name}__ret_known"] = g[f"{name}__lvl_k"].diff()
        if cfg["daily_series"][name]["file"] == "inputs":
            out_cols[f"{name}__unchanged"] = (out_cols[f"{name}__ret"] == 0).astype(int).where(
                out_cols[f"{name}__ret"].notna())
    prod = pd.concat([prod, pd.DataFrame(out_cols)], axis=1)

    # convenience: own market index and own FX (local currency per USD)
    for which in ("market", "fx"):
        label = "mkt" if which == "market" else "fx_local"
        for suffix in ("ret", "ret_known"):
            col = pd.Series(np.nan, index=prod.index)
            for t, p in cfg["producers"].items():
                src = p.get(which)
                if src and f"{src}__{suffix}" in prod:
                    mask = prod["ticker"] == t
                    col[mask] = prod.loc[mask, f"{src}__{suffix}"]
            prod[f"{label}__{suffix}"] = col

    monthly_cols = []
    for name, spec in cfg["monthly_series"].items():
        lvl, mom = monthly_levels(prod, raw["inputs"], name, spec["lag_days"])
        if lvl is None:
            print(f"WARN  monthly {name}: not in raw data", file=sys.stderr)
            continue
        prod[f"{name}__lvl"], prod[f"{name}__mom"] = lvl, mom
        monthly_cols += [f"{name}__lvl", f"{name}__mom"]

    # spreads: levels as of each producer's close, overlap and strict
    spread_cols, sp_stats = [], {}
    for name, spec in (cfg.get("spread_series") or {}).items():
        native, st = build_spread(name, spec, raw, buffer)
        sp_stats[name] = st
        if native is None:
            print(f"WARN  spread {name}: missing leg(s) {', '.join(st.get('missing_legs', []))}", file=sys.stderr)
            continue
        lo = pd.Series(np.nan, index=prod.index)
        lk = pd.Series(np.nan, index=prod.index)
        for t, g in prod.groupby("ticker", sort=False):
            lo.loc[g.index] = asof_levels(g, native, shift, spec["max_age_days"])[0]
            lk.loc[g.index] = asof_levels(g, native, pd.Timedelta(0), spec["max_age_days"])[0]
        prod[f"{name}__lvl"], prod[f"{name}__lvl_known"] = lo, lk
        spread_cols += [f"{name}__lvl", f"{name}__lvl_known"]

    # weekly, from the same levels
    wk_carry = monthly_cols + spread_cols
    weekly = build_weekly(prod, level_cols, wk_carry, cfg["weekly_anchor"])
    for t, p in cfg["producers"].items():
        for which, label in (("market", "mkt"), ("fx", "fx_local")):
            src = p.get(which)
            for suffix in ("ret", "ret_known"):
                if f"{label}__{suffix}" not in weekly:
                    weekly[f"{label}__{suffix}"] = np.nan
                if src and f"{src}__{suffix}" in weekly:
                    m = weekly["ticker"] == t
                    weekly.loc[m, f"{label}__{suffix}"] = weekly.loc[m, f"{src}__{suffix}"]

    # write
    daily = prod.drop(columns=level_cols + ["lp"])
    daily["close_utc"] = daily["close_utc"].dt.strftime("%Y-%m-%dT%H:%MZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    daily.to_csv(OUT_DIR / "panel_daily.csv", index=False, date_format="%Y-%m-%d", float_format="%.8g")
    weekly.to_csv(OUT_DIR / "panel_weekly.csv", index=False, date_format="%Y-%m-%d", float_format="%.8g")
    write_quality(OUT_DIR / "panel_quality.md", cfg, p_stats, s_stats, lag_table, daily, weekly,
                  [n for n in series_names], sp_stats)
    print(f"wrote data/processed/panel_daily.csv: {daily.shape[0]} rows x {daily.shape[1]} columns")
    print(f"wrote data/processed/panel_weekly.csv: {weekly.shape[0]} rows x {weekly.shape[1]} columns")
    print("wrote data/processed/panel_quality.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
