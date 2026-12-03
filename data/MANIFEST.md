# Data manifest

Generated 2026-12-03T16:25:26+00:00 by `scripts/fetch/`. Do not edit by hand.

## Files

| File | Rows | Date range | Last retrieved (UTC) | SHA-256 |
|---|---|---|---|---|
| prices/shares_daily.csv | 47192 | 2015-01-02 to 2026-12-02 | 2026-12-02T10:49:26+00:00 | `d2ee4e4a56b0e254...` |
| inputs/inputs_daily.csv | 81308 | 2007-01-01 to 2026-12-03 | 2026-12-03T16:07:54+00:00 | `8f89a1fd83d72d6c...` |
| products/products_daily.csv | 0 |  to  | - | `d7f5f5e5758917e8...` |
| factors/factors_daily.csv | 33042 | 2015-01-01 to 2026-12-02 | 2026-12-02T11:57:32+00:00 | `43446cc0710077b0...` |
| prices/crosscheck_alphavantage_daily.csv | 408 | 2026-07-09 to 2026-12-01 | 2026-12-02T10:58:41+00:00 | `fd7fc118da0d468e...` |
| fundamentals/edgar_facts.csv | 14996 | 2009-07-30 to 2026-11-10 | 2026-12-03T13:56:51+00:00 | `1f2196f8125af047...` |
| fundamentals/edgar_filings.csv | 2595 | 1994-03-24 to 2026-12-03 | 2026-12-03T15:42:29+00:00 | `eeec4adf608eec01...` |
| fundamentals/edinet_facts.csv | 12092 | 2017-02-03 to 2026-11-09 | 2026-12-03T13:57:01+00:00 | `a846d39224dd69fb...` |
| consensus/consensus_yahoo.csv | not created | | | |
| consensus/consensus_alphavantage.csv | 2554 | 2026-12-03 to 2026-12-03 | 2026-12-03T16:23:50+00:00 | `ed59f8b1b886a66d...` |

## Sources

- **prices/shares_daily.csv**: Yahoo Finance chart endpoint (unofficial, no key). Daily OHLC, adj_close and volume for 10 producers.
- **inputs/inputs_daily.csv**: FRED CSV endpoint (no key) for steel and scrap PPIs, gas/LNG/iron-ore series and Brent/WTI spot oil; Yahoo Finance futures for HRC, iron ore, TTF and Henry Hub (and HMS scrap CFR Turkey, latest day only), and adjusted closes for Warrior Met Coal (HCC, coking-coal proxy), Sims Ltd (SGM.AX, scrap proxy, dated in Sydney time) and the BDRY freight ETF; Sina Finance for Chinese futures, main contract close and open interest: Dalian coking coal, coke and iron ore, Shanghai hot-rolled coil and rebar; FRED for US iron and steel capacity utilisation and industrial production (Fed G.17); ENTSO-E Transparency Platform for DE-LU and FR day-ahead power (needs ENTSOE_TOKEN).
- **products/products_daily.csv**: No free source configured yet. File holds the header only.
- **factors/factors_daily.csv**: FX: Fed H.10 noon NY rates via FRED CSV endpoint (no key; published weekly), plus Yahoo Finance FX as a cross-check. Indices: Yahoo Finance (S&P 500, STOXX 600, EURO STOXX 50, Nikkei 225, KOSPI). Yahoo bars dated in the exchange time zone.
- **fundamentals/edgar_facts.csv**: SEC EDGAR XBRL company facts API (no key; needs SEC_USER_AGENT with a contact). Selected us-gaap, ifrs-full and dei facts for NUE, STLD, CLF and MT as filed in 10-K, 10-Q, 20-F and 6-K reports; date = filing date.
- **fundamentals/edgar_filings.csv**: SEC EDGAR submissions API (no key; needs SEC_USER_AGENT). Filing list for NUE, STLD, CLF and MT: 8-K (with item numbers; Item 2.02 = results release), 6-K, 10-Q, 10-K and 20-F, with filing date and acceptance time; date = filing date.
- **fundamentals/edinet_facts.csv**: Japan FSA EDINET API v2 (needs EDINET_API_KEY). Numeric consolidated facts for the report's own period from the CSV version of annual, quarterly and semi-annual reports of Nippon Steel and JFE; date = submission date.
- **consensus/consensus_yahoo.csv**: Yahoo Finance quoteSummary (unofficial; session cookie and crumb, no key). Analyst consensus for the 10 producers: EPS and revenue estimates by period, EPS trend and revisions, price targets and recommendations, next earnings date. Stored when a value changes; date = first day seen.
- **consensus/consensus_alphavantage.csv**: Alpha Vantage EARNINGS_ESTIMATES and the analyst fields of OVERVIEW (free key, needs ALPHAVANTAGE_API_KEY) for NUE, STLD, CLF and MT. Same layout as the Yahoo file; stored when a value changes.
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
| brent_spot | 3021 | 2015-01-02 | 2026-11-24 |
| cn_hrc_shfe | 2898 | 2015-01-05 | 2026-12-03 |
| cn_hrc_shfe_oi | 2898 | 2015-01-05 | 2026-12-03 |
| cn_rebar_shfe | 2897 | 2015-01-05 | 2026-12-03 |
| cn_rebar_shfe_oi | 2897 | 2015-01-05 | 2026-12-03 |
| coke_dce | 2896 | 2015-01-05 | 2026-12-03 |
| coke_dce_oi | 2896 | 2015-01-05 | 2026-12-03 |
| coking_coal_dce | 2894 | 2015-01-05 | 2026-12-02 |
| coking_coal_dce_oi | 2894 | 2015-01-05 | 2026-12-02 |
| eu_gas_wb | 142 | 2015-01-01 | 2026-10-01 |
| eu_power_de_da | 2989 | 2018-09-30 | 2026-12-03 |
| eu_power_fr_da | 4353 | 2015-01-04 | 2026-12-03 |
| freight_bdry | 2186 | 2018-03-22 | 2026-12-01 |
| henry_hub_futures | 3002 | 2015-01-02 | 2026-12-02 |
| iron_ore_dce | 2898 | 2015-01-05 | 2026-12-03 |
| iron_ore_dce_oi | 2898 | 2015-01-05 | 2026-12-03 |
| iron_ore_futures | 4045 | 2010-10-14 | 2026-12-02 |
| iron_ore_wb | 238 | 2007-01-01 | 2026-10-01 |
| jp_lng_wb | 142 | 2015-01-01 | 2026-10-01 |
| met_coal_hcc | 5882 | 2017-04-13 | 2026-12-01 |
| scrap_hms_turkey_futures | 1 | 2026-11-20 | 2026-11-20 |
| scrap_sims | 3020 | 2015-01-02 | 2026-12-02 |
| ttf_gas_futures | 2295 | 2017-10-23 | 2026-12-02 |
| us_baa_10y | 2974 | 2015-01-02 | 2026-12-01 |
| us_henry_hub_spot | 3000 | 2015-01-02 | 2026-11-24 |
| us_hrc_futures | 4524 | 2008-10-20 | 2026-12-03 |
| us_hy_oas | 786 | 2023-12-04 | 2026-12-02 |
| us_scrap_ppi | 238 | 2007-01-01 | 2026-10-01 |
| us_steel_capu | 142 | 2015-01-01 | 2026-10-01 |
| us_steel_ip | 142 | 2015-01-01 | 2026-10-01 |
| us_steel_mill_ppi | 238 | 2007-01-01 | 2026-10-01 |
| us_term_10y2y | 2980 | 2015-01-02 | 2026-12-02 |
| vix | 3031 | 2015-01-02 | 2026-12-02 |
| wti_spot | 2971 | 2015-01-02 | 2026-11-24 |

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

## Coverage: fundamentals/edgar_facts.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| CLF | 4457 | 2009-07-30 | 2026-10-20 |
| MT | 1004 | 2018-02-15 | 2026-03-06 |
| NUE | 4450 | 2009-08-11 | 2026-11-10 |
| STLD | 5085 | 2009-08-07 | 2026-10-23 |

## Coverage: fundamentals/edgar_filings.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| CLF | 815 | 1994-03-28 | 2026-12-02 |
| MT | 832 | 2007-11-13 | 2026-12-03 |
| NUE | 357 | 1994-03-24 | 2026-11-10 |
| STLD | 591 | 1997-05-13 | 2026-11-10 |

## Coverage: fundamentals/edinet_facts.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| 5401.T | 6004 | 2017-02-09 | 2026-11-09 |
| 5411.T | 6088 | 2017-02-03 | 2026-11-06 |

## Coverage: consensus/consensus_alphavantage.csv

| ticker | Rows | First | Last |
|---|---|---|---|
| CLF | 631 | 2026-12-03 | 2026-12-03 |
| MT | 661 | 2026-12-03 | 2026-12-03 |
| NUE | 631 | 2026-12-03 | 2026-12-03 |
| STLD | 631 | 2026-12-03 | 2026-12-03 |
