# Data manifest

Generated 2026-11-30T12:03:48+00:00 by `scripts/fetch/`. Do not edit by hand.

## Files

| File | Rows | Date range | Last retrieved (UTC) | SHA-256 |
|---|---|---|---|---|
| prices/shares_daily.csv | 29710 | 2015-01-02 to 2026-11-26 | 2026-11-26T18:11:54+00:00 | `4f3ba201e3165fd3...` |
| inputs/inputs_daily.csv | 11258 | 2015-01-02 to 2026-11-26 | 2026-11-26T18:11:58+00:00 | `df63829f6ff62c4e...` |
| products/products_daily.csv | 0 |  to  | - | `d7f5f5e5758917e8...` |
| prices/crosscheck_alphavantage_daily.csv | 400 | 2026-07-09 to 2026-11-27 | 2026-11-30T12:03:08+00:00 | `38bd1a4aaba86d8a...` |

## Sources

- **prices/shares_daily.csv**: Yahoo Finance chart endpoint (unofficial, no key). Daily OHLC, adj_close and volume for 10 producers.
- **inputs/inputs_daily.csv**: FRED CSV endpoint (no key) for PPI and gas/LNG/iron-ore series; Yahoo Finance futures for HRC, iron ore, TTF and Henry Hub; ENTSO-E Transparency Platform for DE-LU and FR day-ahead power (needs ENTSOE_TOKEN).
- **products/products_daily.csv**: No free source configured yet. File holds the header only.
- **prices/crosscheck_alphavantage_daily.csv**: Alpha Vantage TIME_SERIES_DAILY (free key, needs ALPHAVANTAGE_API_KEY). Last 100 trading days, unadjusted closes. Cross-check only; no adj_close.

## Coverage: prices/shares_daily.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| 004020.KS | 2916 | 2015-01-02 | 2026-11-25 |
| 005490.KS | 2916 | 2015-01-02 | 2026-11-25 |
| 5401.T | 2926 | 2015-01-05 | 2026-11-25 |
| 5411.T | 2926 | 2015-01-05 | 2026-11-25 |
| CLF | 2993 | 2015-01-02 | 2026-11-25 |
| MT | 2993 | 2015-01-02 | 2026-11-25 |
| NUE | 2993 | 2015-01-02 | 2026-11-25 |
| STLD | 2993 | 2015-01-02 | 2026-11-25 |
| SZG.DE | 3027 | 2015-01-02 | 2026-11-26 |
| TKA.DE | 3027 | 2015-01-02 | 2026-11-26 |

## Coverage: inputs/inputs_daily.csv

| series | Rows | First | Last |
|---|---|---|---|
| henry_hub_futures | 2995 | 2015-01-02 | 2026-11-26 |
| iron_ore_futures | 2992 | 2015-01-02 | 2026-11-25 |
| ttf_gas_futures | 2289 | 2017-10-23 | 2026-11-26 |
| us_hrc_futures | 2982 | 2015-01-02 | 2026-11-26 |

## Coverage: prices/crosscheck_alphavantage_daily.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| CLF | 100 | 2026-07-09 | 2026-11-27 |
| MT | 100 | 2026-07-09 | 2026-11-27 |
| NUE | 100 | 2026-07-09 | 2026-11-27 |
| STLD | 100 | 2026-07-09 | 2026-11-27 |
