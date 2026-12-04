# Track A findings: next-month volatility and drawdown risk

Design: `prereg/track_a.md` (committed 2026-12-04, with an Amendment committed before the first development run). Settings: `configs/track_a.yaml`. Code: `scripts/features/build_track_a.py`, `scripts/analysis/track_a.py`. Runs: `experiments/trials.csv` (2 development runs, 1 test run).

## What was tested
- **Target:** next-month realised variance of each producer (Yang-Zhang from adjusted daily OHLC) and of the equal-weight basket (daily returns with a correction for the members' different closing times).
- **Models:**
  - EWMA (λ 0.94);
  - GJR-GARCH(1,1) with Student t errors;
  - HAR, pooled across producers with producer intercepts;
  - HAR-X: HAR plus seven fixed features:
    - regional index volatility, SHFE HRC volatility, Dalian iron ore volatility and the absolute HRC return, all over the past month;
    - VIX and the Baa spread;
    - a results-release flag.
- **Method:** walk forward with monthly refits.
- **Primary test:** pooled QLIKE of HAR-X against the best baseline. The best baseline was chosen on development by a fixed rule.
- **Variants:** 4 volatility models; 3 drawdown models; 5 basket strategies × 2 caps. Placebos and robustness checks in development.
- **QLIKE** is a loss for variance forecasts: 0 for a perfect forecast, and it penalises forecasts that are too low more than ones that are too high.

## Development (2017-01 to 2023-12; 84 months, 834 producer-months)
- **Best baseline: HAR.** Pooled QLIKE: HAR 0.168, GJR-GARCH 0.175, EWMA 0.215.
  - HAR beats EWMA (22% lower loss, p 0.001), but not GJR-GARCH (p 0.26).
- **HAR-X was 3% worse than HAR** (0.173; p 0.68).
  - Worse in 2017-2019 and 2022-2023, slightly better in 2020-2021 and in Europe.
  - For the basket, HAR-X was 12% worse.
- **Placebos found no feature signal:**
  - 27% of 200 runs with features shuffled across months did at least as well as the real features.
  - The regional index helped about as much when each producer got the wrong region's index.
  - The release flag helped neither in the right month nor one month later.
- **Drawdown risk:** no model beat each producer's historical frequency of -15% months.
- **Basket with volatility targeting** (2018-01 to 2023-12, 10 bps):
  - Every scaled version had a lower Sharpe ratio than buy-and-hold: 0.12 to 0.23 unlevered, against 0.37.
  - The HRC tilt was the only variant above buy-and-hold: 0.39, maximum drawdown -49% against -64%.

## Test period (2024-01 to 2026-10; run once on 2026-12-04; 34 months, 340 producer-months)
- **Decision rule: "consistent but unproven".**
  - HAR-X's pooled QLIKE (0.160) is 5.8% below HAR's (0.170), but the one-sided Diebold-Mariano p is 0.15.
  - 95% interval for the difference: about -16% to +5% of HAR's loss.
  - Both HAR and HAR-X are in the 90% model confidence set; GJR-GARCH and EWMA are out.
- **By series** (Benjamini-Hochberg over 11):
  - HAR-X is better for 7 of the 10 producers. Only CLF is significant after the correction (adjusted p 0.03).
  - HAR-X is worse for both Korean producers, for thyssenkrupp, and for the basket (QLIKE 0.279 vs 0.269).
- **By region:** HAR-X is better in the US, Europe and Japan, and worse in Korea. In Europe that is despite thyssenkrupp.
- **Robustness:** HAR-X also wins on MSE of log volatility, and with the Parkinson and close-to-close targets.
- **Baselines again:** HAR beats EWMA (p 0.0001), not GJR-GARCH (p 0.21).
- **Drawdown risk:**
  - The logits on HAR and HAR-X forecasts improve the pooled Brier score slightly against historical frequency (0.139 and 0.140 vs 0.142, about 2%). The Brier score is the mean squared error of a probability forecast.
  - HAR-X against historical frequency is significant after the correction for MT. It is also significant for Nippon Steel, which had no events in the test, so that result is trivial.
  - No useful gain overall.
- **Basket strategies** (34 months, 10 bps; descriptive: a Sharpe ratio over 2.8 years has a standard error of about 0.6):

  | Strategy | Sharpe | Max drawdown | Turnover a year |
  |---|---|---|---|
  | Buy-and-hold | 0.69 | -30% | 0 |
  | HAR-scaled | 0.68 | -29% | |
  | HAR-X-scaled | 0.65 | | |
  | EWMA-scaled | 0.65 | | |
  | HAR-scaled with HRC tilt | 0.82 | -20% | 2.9 |

  - With the 1.5x cap, scaling lowers the Sharpe ratio (0.51 to 0.66).

## Reading
- **Volatility models:** HAR is a strong, simple baseline, clearly better than EWMA in both periods. GJR-GARCH is close behind.
- **The free steel and macro features didn't show a reliable gain.**
  - They hurt in development, where placebos matched them, and helped by 6% in the test, which is not significant.
  - 34 test months can detect only about a 21% gain (power section of the pre-registration), so the test can neither confirm nor rule out a gain of a few percent.
- **Volatility targeting adds no value for this basket in either period.**
  - The basket's monthly returns are more volatile than its daily volatility implies (15% to 114% more each year in development), so the target is undershot.
  - Exposure falls after spikes that then reverse.
- **The HRC tilt reduced risk in both periods** (Sharpe 0.39 vs 0.37 in development, 0.82 vs 0.69 in the test; lower drawdowns). This agrees with Stage 3: the HRC lead works as a risk-reducing timing rule.
  - Its turnover is about 2.4 to 2.9 times capital a year.
  - The samples are too short to prove an edge.

## What happens next (by the decision rule)
- HAR-X goes to the forward ledger as the risk model, with HAR alongside. The HAR-scaled basket with the HRC tilt is recorded too.
- Forecasts are committed before each month starts. The ledger is the only clean evidence left for these models.
