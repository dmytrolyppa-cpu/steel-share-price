# Pre-registration: Track A, risk forecasting (next-month volatility and drawdown risk)

Committed on 2026-12-04, before any risk model was fitted or evaluated. Test-period prices (2024-01 to 2026-10) have been seen in Stages 0-3, but no volatility or drawdown model has been fitted to them (accepted 2026-12-04, `docs/DECISIONS.md`). Descriptive statistics for 2015-2023 were computed for the power section below (Yang-Zhang volatility, cross-correlation, drawdown base rates); nothing from 2024 onward. Changes after the commit go in "Amendments" at the end.

Decisions taken with the user on 2026-12-04 (pooled primary test, -15% drawdown, expanding-median target, release calendar) are recorded in `docs/DECISIONS.md`.

## 1. Question and decision
- **Question:** do free steel-market and macro data improve next-month volatility forecasts for the ten producers and their equal-weight basket beyond standard volatility models?
- **Decision it drives:** how much to hold of the steel basket next month (position size), by volatility targeting. Per-producer forecasts serve position limits and the pooled statistical test.
- **Mechanism and evidence so far:** volatility is persistent and partly predictable (lag-1 autocorrelation of monthly log volatility 0.65, median over producers, 2015-2023). Steel equities are exposed to Chinese steel prices (the one-month SHFE HRC lead survived the Stage 3 holdout), to market-wide risk (VIX, credit spreads) and to scheduled results releases. Standard models (HAR, EWMA, GARCH) use only the stock's own past returns. Stages 0-3 found returns close to unpredictable; volatility is the more forecastable quantity.

## 2. Data
- **Universe:** NUE, STLD, CLF, MT, TKA.DE, SZG.DE, 5401.T, 5411.T, 005490.KS, 004020.KS, and their equal-weight basket (local currency, rebalanced monthly).
- **Periods:** history from 2015-01 (first feature month 2015-12, after 12 months of history). Development forecasts 2017-01 to 2023-12 (84 months). Test 2024-01 to 2026-10 (34 months), run once behind `--test`. Forward months from 2026-12 through the ledger (forecasts committed before each month starts).
- **Sources and as-of times:**
  - Daily OHLC, adj_close and volume: Yahoo (`data/raw/prices/shares_daily.csv`). OHLC are scaled by `adj_close/close` before any calculation; raw OHLC jump at Nippon Steel's 2015 share consolidation and 2025-09-29 split, and at ex-dividend dates. Rows with zero volume and high = low are dropped (17-25 a year for the Japanese and Korean listings, 5-8 for the German ones).
  - SHFE HRC and DCE iron ore (Sina main contracts): roll-adjusted daily returns from `panel_daily.csv` (`cn_hrc_shfe__ret_known`, `iron_ore_dce__ret_known`), close only. Iron ore is the Dalian (DCE) contract; SHFE has no iron ore contract.
  - Regional indices (S&P 500, STOXX 600, Nikkei 225, KOSPI): `panel_daily.csv`, `__ret_known` columns.
  - VIX and the Baa minus 10-year Treasury spread (FRED, raw inputs): the panel has no `__lvl_known` column for them, so the Stage 3 rule applies. Use the last value dated strictly before the producer's last trading day of month t; a value more than 10 days old counts as missing.
  - Results release months: for CLF, NUE and STLD, the filing dates of EDGAR 8-K Item 2.02. For MT, TKA.DE, SZG.DE, 5401.T, 5411.T, 005490.KS and 004020.KS, a hand-made calendar `configs/release_calendar.yaml`: the release date of each quarterly or annual result from 2014 onward, taken from the company's investor-relations archive with a source for each. It is collected before any model code is written, and it is used only through the rule in feature 7.
- **Known biases:** the ten producers were chosen in 2026 and all survived; for volatility this matters less than for returns but is disclosed. Yahoo histories can be revised; raw files are append-only with `retrieved_at`, and the as-of retrieval used is logged. The basket is in local currency, so currency risk is excluded.

## 3. Primary specification (one, fixed)
- **Target (producers):** annualised Yang-Zhang variance of month t+1 from adjusted daily OHLC, k = 0.34 / (1.34 + (n+1)/(n-1)), n = trading days in the month. Months with fewer than 15 valid days are excluded (none expected outside data gaps).
- **Target (basket):** Yang-Zhang needs one open and close; the basket has none, and its members close in three time zones. Basket realised variance = 252 × (mean of squared daily equal-weight log returns + 2 × their first-order autocovariance within the month), floored at zero. The lag term corrects for non-synchronous closes (2015-2023 median annualised basket volatility 0.27 with it, 0.23 without).
- **Features (fixed list), all known at the producer's last close of month t:**
  1. log realised volatility of the producer's regional index over month t (`market` in `configs/panel.yaml`; MT uses STOXX 600; the basket uses the mean of the four);
  2. log realised volatility of SHFE HRC over month t;
  3. log realised volatility of DCE iron ore over month t;
  4. absolute SHFE HRC log return over month t;
  5. log VIX, last known value (rule in section 2);
  6. Baa minus 10-year spread, last known value (rule in section 2);
  7. results-release flag: 1 if the producer released results for the same fiscal quarter one year earlier in the calendar month that is now t+1, else 0. This uses only past release dates, so it is known before month t+1 begins. Basket: the share of producers flagged.
- **Baselines:**
  - **HAR-RV (monthly):** log RV(t+1) on log RV(t), log mean RV(t-2..t), log mean RV(t-11..t); RV = the target series. Variance forecast = exp(fit + s²/2), with s² the training residual variance.
  - **EWMA:** λ = 0.94 on adjusted daily close-to-close log returns (zero mean), started 2015-01; forecast = the last day's variance × 252 (flat).
  - **GJR-GARCH(1,1):** Student-t errors, constant mean, on adjusted daily close-to-close log returns in percent; refit each month on all data to date (`arch`); forecast = sum of 1..n-day-ahead variances for the n trading days of month t+1, annualised.
- **Candidate model (HAR-X):** HAR-RV plus features 1-7, OLS on log RV.
- **Estimation:** HAR and HAR-X are pooled across the ten producers with producer intercepts and common slopes (12 producer-months per producer in the first window would not support ten slopes each). The basket has its own HAR and HAR-X; they need 24 training months, so basket evaluation of those two starts 2018-01 (72 development months). Expanding window, refit monthly; the gap equals the horizon (a row with target month t+1 enters training only once month t+1 is complete). Features standardised in the training window; no hyperparameters.
- **Metrics:** primary QLIKE = RV/h - log(RV/h) - 1 (h = variance forecast, RV = realised variance); secondary MSE of log volatility.
- **Statistical tests:**
  - **Primary:** pooled panel. For each month, the mean QLIKE across the ten producers of HAR-X minus that of the best baseline; one-sided Diebold-Mariano on that monthly series, Newey-West lag 2.
  - The **best baseline** is the one of HAR, EWMA and GJR-GARCH with the lowest pooled development QLIKE, fixed before the test.
  - Model confidence set (Hansen, 90%, `arch`) of {EWMA, GJR-GARCH, HAR, HAR-X} on the pooled series and on the basket.
  - Per producer and basket: DM of HAR-X vs the best baseline, Benjamini-Hochberg over the 11 series.

## 4. Power
- **Effective observations:** average cross-correlation of monthly changes in log volatility (a proxy for forecast errors) is 0.40 over 2015-2023, so the ten producers count as N_eff = 10 / (1 + 9 × 0.40) ≈ 2.2 series.
- **Detectable effect:** for a loss differential, a model that removes a fraction ρ² of the baseline's error variance gives a DM t-statistic of about (ρ/2)·√T (Gaussian errors; heavier-tailed QLIKE does worse). t ≈ 2 needs ρ² ≈ 16/T.

  | Sample | T effective | Smallest detectable loss reduction |
  |---|---|---|
  | One producer or the basket, test (34 months) | 34 | ≈ 47% |
  | Pooled panel, test | 34 × 2.2 ≈ 75 | ≈ 21% |
  | Pooled panel, development (84 months) | 84 × 2.2 ≈ 185 | ≈ 9% |
  | Pooled panel, development + test | 118 × 2.2 ≈ 260 | ≈ 6% |

- **Realistic effect:** exogenous variables added to a HAR model usually cut out-of-sample loss by roughly 2-10%. Differences between baselines (EWMA vs HAR vs GARCH) are often 10-30%.
- **Reading:** the test period can confirm only an unusually large feature gain. A null result there is expected even if the features help a little; the decision rule below takes this into account, and the forward ledger is the route to more evidence. Baseline-vs-baseline differences and the economic test are better powered.

## 5. Decision rule
- **"Supported" if:** HAR-X's pooled test-period QLIKE is lower than the best baseline's with one-sided DM p < 0.05, and HAR-X is in the 90% model confidence set.
- **"Consistent but unproven" if:** HAR-X's pooled test QLIKE is lower than the best baseline's, but p ≥ 0.05.
- **"Not supported" if:** HAR-X's pooled test QLIKE is equal to or higher than the best baseline's.
- **What we do:** supported or consistent: HAR-X goes to the forward ledger as the risk model, with the best baseline alongside. Not supported: the best baseline goes to the ledger alone, and the steel features are dropped from risk models. In every case, the result is written up in `docs/findings/track_a.md`.

## 6. Secondary analyses (labelled exploratory where stated)
- **Drawdown risk:** event = the maximum peak-to-trough fall of the adjusted close path within month t+1, starting from the last close of month t, worse than -15%. 2015-2023 base rates: producers 21% of months on average (8% for the least volatile, 50% for CLF), basket 11% (about 4 events expected in the 34 test months). Model: logistic regression of the event on log forecast volatility, pooled with producer intercepts, using (a) the best baseline's forecast, (b) HAR-X's. Baseline: each producer's expanding historical frequency. Metrics: Brier score and log loss; reliability table. Not a primary test (too few basket events).
- **Economic test (basket):**
  - **Rule:** at the end of month t, weight w = min(cap, target / σ̂(t+1)); the rest in cash at 0%. The trade is executed at the close of the first trading day of month t+1, so every member's forecast uses data known before its trade.
  - **Caps and target:** cap 1.0 (unlevered) and 1.5. Target: the expanding median of the basket's realised volatility to date, so average exposure is about 1.
  - **Strategies:** buy-and-hold (w = 1), EWMA-scaled, best-baseline-scaled, HAR-X-scaled.
  - **Costs and reporting:** 10 bps per side on |Δw| (0 and 25 bps reported too). Reported: return, volatility, Sharpe ratio, maximum drawdown, realised volatility relative to target per year, turnover, average exposure. The Sharpe standard error over 34 months is about √(1/2.8) ≈ 0.6, so the test is descriptive and makes no "supported" claim.
- **HRC tilt (pre-registered, applied after the volatility rule):** w_tilt = w × 1.0 if the SHFE HRC log return over month t is positive, else w × 0.5. Compared with the untilted rule, same costs. One variant only.
- **Baselines compared with each other** (HAR vs EWMA vs GJR-GARCH): pooled DM, reported.
- **MSE of log volatility** for all comparisons.

## 7. Falsification and robustness
- **Placebo 1 (shuffled features):** features 1-7 permuted across months, using the same permutation for all producers, 200 permutations, development only. HAR-X's real pooled QLIKE gain must exceed the 95th percentile of the permuted gains.
- **Placebo 2 (wrong market):** each producer gets another region's index volatility (US → JP, EU → KR, JP → US, KR → EU). The gain from feature 1 should shrink.
- **Placebo 3 (release flag moved one month later):** the gain from feature 7 should disappear.
- **Robustness:** subperiods 2017-2019, 2020-2021, 2022-2023 (development); regions; without 2020; Parkinson and close-to-close variance in place of Yang-Zhang (MSE of log vol only).

## 8. Multiple testing
- **Family 1 (primary):** pooled HAR-X vs best baseline. One test.
- **Family 2:** HAR-X vs best baseline per series, 11 tests, Benjamini-Hochberg q = 0.10.
- **Family 3:** drawdown models vs historical frequency, 11 series, Benjamini-Hochberg q = 0.10.
- **Economic tests:** descriptive. If more than the listed strategies are ever compared, report Hansen's SPA test.
- **Development variants allowed:** at most 5 logged runs (`experiments/trials.csv`) that change anything, for bug fixes only. The feature list, models and metrics above are fixed. Any change goes in Amendments before `--test` is run.

## Amendments
- **2026-12-04, before any development result.** The original text left these implementation details open. They are fixed here (in `configs/track_a.yaml` and the code) before the first development run.
  1. **HAR terms:** the 3-month mean needs at least 2 of 3 months, and the 12-month mean at least 10 of 12. Three Korean months have fewer than 15 trading days, so their variance is missing.
  2. **One common sample:** every model comparison uses only the rows where the target and all four models' forecasts exist.
  3. **GJR-GARCH horizon:** the number of trading days in the target month, taken from the data (exchange calendars are published in advance), or 21 if it is unknown.
  4. **Basket features:**
     - feature 1 = log of the mean realised variance of the four regional indices, each taken from one producer's row (NUE, TKA.DE, 5401.T, 005490.KS);
     - features 2-4 from POSCO's row (Seoul closes after Shanghai);
     - VIX and Baa as of NUE's last trading day of the month;
     - feature 7 = the share of the ten producers that are flagged.
  5. **Release dates:**
     - CLF, NUE, STLD: the filing date of each 8-K with Item 2.02;
     - the other seven: `release_date` in `configs/release_calendar.yaml` (Salzgitter's earlier ad-hoc disclosures are not used);
     - feature 7 = 1 if any release fell in the calendar month twelve months before the target month.
  6. **Drawdown logit:**
     - trained on the model's past out-of-sample forecasts, so it needs 24 months of them;
     - unpenalised (C = 1e6);
     - producers pooled with producer intercepts; the basket has its own logit;
     - development evaluation therefore starts 2019-01 for producers and 2020-01 for the basket;
     - the historical-frequency baseline uses each series' events from 2015.
  7. **Economic test:**
     - each member's holding period runs from the close of its first trading day of month t+1 to the close of its first trading day of month t+2;
     - the basket return is the equal-weight mean of the members' simple returns, and cash earns 0%;
     - costs are charged on changes in exposure only (rebalancing across members is the same for every strategy and is not charged);
     - development window 2018-01 to 2023-12 (the last holding period ends on the first trading day of 2024-01).
  8. **HRC tilt:** applied to the best baseline's volatility rule, because that model goes to the forward ledger in every outcome. Both caps; one variant.
  9. **Placebos 2 and 3:** a feature's gain is HAR-X's QLIKE without the feature minus its QLIKE with it, compared between the real and the placebo feature. Placebo 1's gain is measured against the best baseline.
  10. **Basket EWMA and GJR-GARCH:** run on daily basket returns, as written. They lack the lag correction that the basket target has, so they are biased down for the basket. This is flagged in the summary, and the design is not changed.
