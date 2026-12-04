# Status

As of 2026-12-04. Keep this file short: current state and next step only. Decisions go in `docs/DECISIONS.md`, results in `docs/findings/`.

## Where the research stands
- **Finished (2026-11-30 to 2026-12-03):** data pipeline; Stages 0-3; margins and consensus tests for the US producers. With free data, weekly and monthly returns of the ten producers are close to unpredictable: public commodity and earnings information is priced within days. The only effect that survived a true holdout is the one-month Chinese SHFE HRC lead on raw returns (+1.9% per SD on the holdout, p 0.06), a risk-reducing timing signal. The Stage 3 holdout (returns 2025-01 to 2026-10) is used.
- **Track A test run (2026-12-04): "consistent but unproven".**
  - HAR-X (HAR plus seven steel and macro features) had 5.8% lower QLIKE than HAR over 2024-01 to 2026-10 (p 0.15). In development it was 3% worse.
  - HAR beats EWMA clearly in both periods.
  - Volatility targeting adds nothing for the basket. The HRC tilt lowered risk in both periods.
  - Findings: `docs/findings/track_a.md`. The Track A test period is used.
- **Pipeline:** daily refresh on weekdays at 23:37 by a systemd user timer (from 2026-12-04; see `scripts/systemd/README.md`). Consensus snapshots accumulate from 2026-12-03, CME Turkish scrap futures from 2026-11.

## Current program (agreed 2026-12-04)
- **Track A, this repo: risk forecasting.** Next-month realised volatility (Yang-Zhang from daily OHLC) and the chance of a drawdown worse than -15%, for each producer and the equal-weight basket. Baselines HAR-RV, EWMA (0.94), GJR-GARCH; QLIKE and MSE of log volatility, Diebold-Mariano, model confidence set. Development 2017-2023; test 2024-01 to 2026-10, run once; then forward months. Economic test: volatility-targeted basket (unlevered, and capped at 1.5x), then the HRC lead as a pre-registered tilt, 10 bps.
- **Track B, `metals-equity-research`:** about 100-150 global metals and mining stocks; does a commodity's futures return in month t predict its producers' equities in month t+1? Non-steel groups are the primary test. Membership from SEC N-PORT ETF holdings from 2019; the bias before 2019 is disclosed.
- **Track C, `metals-equity-research`, alongside:** options data (check whether the Alpha Vantage free key serves HISTORICAL_OPTIONS; if so, month-end back-fill for NUE, STLD, CLF, MT); EDGAR text (8-K earnings releases, MD&A), Loughran-McDonald dictionary first, then FinBERT. Options are data only; trading waits for paper trading.
- **Forward ledger:** to set up for the HRC lead and the Track A models (forecasts committed before each month starts).

## Next steps
1. Retire the scheduled Claude task once the systemd timer has run (first run 2026-12-04 23:37).
2. Forward ledger: freeze HAR-X and HAR (Track A), the HAR-scaled basket with the HRC tilt, and the HRC lead. Commit each month's forecasts before the month starts; the first is 2027-01, due by 2026-12-31.
3. Create `metals-equity-research`; start the Track C collectors first, because their history needs time.

## Open items
- Korea fundamentals wait for an OpenDART key; MT and Japan margins deferred.
- Paid data only if a hypothesis is strong enough (for example a premium Alpha Vantage key for options and transcripts).
- GitHub Pro (private repos with branch protection) if it becomes worthwhile; both repos public for now.
