# Data manifest

Generated 2026-12-02T11:57:38+00:00 by `scripts/fetch/`. Do not edit by hand.

## Files

| File | Rows | Date range | Last retrieved (UTC) | SHA-256 |
|---|---|---|---|---|
| prices/shares_daily.csv | 47192 | 2015-01-02 to 2026-12-02 | 2026-12-02T10:49:26+00:00 | `d2ee4e4a56b0e254...` |
| inputs/inputs_daily.csv | 22179 | 2015-01-01 to 2026-12-03 | 2026-12-02T10:49:32+00:00 | `75aa019a2ba274c9...` |
| products/products_daily.csv | 0 |  to  | - | `d7f5f5e5758917e8...` |
| factors/factors_daily.csv | 33042 | 2015-01-01 to 2026-12-02 | 2026-12-02T11:57:32+00:00 | `43446cc0710077b0...` |
| prices/crosscheck_alphavantage_daily.csv | 408 | 2026-07-09 to 2026-12-01 | 2026-12-02T10:58:41+00:00 | `fd7fc118da0d468e...` |

## Sources

- **prices/shares_daily.csv**: Yahoo Finance chart endpoint (unofficial, no key). Daily OHLC, adj_close and volume for 10 producers.
- **inputs/inputs_daily.csv**: FRED CSV endpoint (no key) for PPI and gas/LNG/iron-ore series; Yahoo Finance futures for HRC, iron ore, TTF and Henry Hub; ENTSO-E Transparency Platform for DE-LU and FR day-ahead power (needs ENTSOE_TOKEN).
- **products/products_daily.csv**: No free source configured yet. File holds the header only.
- **factors/factors_daily.csv**: FX: Fed H.10 noon NY rates via FRED CSV endpoint (no key; published weekly), plus Yahoo Finance FX as a cross-check. Indices: Yahoo Finance (S&P 500, STOXX 600, EURO STOXX 50, Nikkei 225, KOSPI). Yahoo bars dated in the exchange time zone.
- **prices/crosscheck_alphavantage_daily.csv**: Alpha Vantage TIME_SERIES_DAILY (free key, needs ALPHAVANTAGE_API_KEY). Last 100 trading days, unadjusted closes. Cross-check only; no adj_close.

## Coverage: prices/shares_daily.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| 004020.KS | 4279 | 2015-01-02 | 2026-12-02 |
| 005490.KS | 5837 | 2015-01-02 | 2026-12-02 |
| 5401.T | 4776 | 2015-01-05 | 2026-12-02 |
| 5411.T | 4757 | 2015-01-05 | 2026-12-02 |
| CLF | 3651 | 2015-01-02 | 2026-12-01 |
| MT | 4968 | 2015-01-02 | 2026-12-01 |
| NUE | 5195 | 2015-01-02 | 2026-12-01 |
| STLD | 5243 | 2015-01-02 | 2026-12-01 |
| SZG.DE | 4603 | 2015-01-02 | 2026-12-02 |
| TKA.DE | 3883 | 2015-01-02 | 2026-12-02 |

## Coverage: inputs/inputs_daily.csv

| series | Rows | First | Last |
|---|---|---|---|
| eu_gas_wb | 142 | 2015-01-01 | 2026-10-01 |
| eu_power_de_da | 2987 | 2018-09-30 | 2026-12-03 |
| eu_power_fr_da | 4351 | 2015-01-04 | 2026-12-02 |
| henry_hub_futures | 2999 | 2015-01-02 | 2026-12-02 |
| iron_ore_futures | 2995 | 2015-01-02 | 2026-12-01 |
| iron_ore_wb | 142 | 2015-01-01 | 2026-10-01 |
| jp_lng_wb | 142 | 2015-01-01 | 2026-10-01 |
| ttf_gas_futures | 2293 | 2017-10-23 | 2026-12-02 |
| us_henry_hub_spot | 3000 | 2015-01-02 | 2026-11-24 |
| us_hrc_futures | 2986 | 2015-01-02 | 2026-12-02 |
| us_steel_mill_ppi | 142 | 2015-01-01 | 2026-10-01 |

## Coverage: factors/factors_daily.csv

| series | Rows | First | Last |
|---|---|---|---|
| fx_eurusd_h10 | 2972 | 2015-01-02 | 2026-11-23 |
| fx_eurusd_yahoo | 3102 | 2015-01-01 | 2026-12-02 |
| fx_usdjpy_h10 | 2972 | 2015-01-02 | 2026-11-23 |
| fx_usdjpy_yahoo | 3102 | 2015-01-01 | 2026-12-02 |
| fx_usdkrw_h10 | 2972 | 2015-01-02 | 2026-11-23 |
| fx_usdkrw_yahoo | 3102 | 2015-01-01 | 2026-12-02 |
| idx_eu_stoxx50 | 2996 | 2015-01-05 | 2026-12-02 |
| idx_eu_stoxx600 | 2997 | 2015-01-05 | 2026-12-02 |
| idx_jp_nikkei225 | 2910 | 2015-01-05 | 2026-12-02 |
| idx_kr_kospi | 2921 | 2015-01-02 | 2026-12-02 |
| idx_us_sp500 | 2996 | 2015-01-02 | 2026-12-01 |

## Coverage: prices/crosscheck_alphavantage_daily.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| CLF | 102 | 2026-07-09 | 2026-12-01 |
| MT | 102 | 2026-07-09 | 2026-12-01 |
| NUE | 102 | 2026-07-09 | 2026-12-01 |
| STLD | 102 | 2026-07-09 | 2026-12-01 |
