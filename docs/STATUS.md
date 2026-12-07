# Status

As of 2026-12-07. Keep this file short: current state and next step only. Decisions go in `docs/DECISIONS.md`, results in `docs/findings/`.

## Where the research stands
- **Finished (2026-11-30 to 2026-12-03):** data pipeline; Stages 0-3; margins and consensus tests for the US producers. With free data, weekly and monthly returns of the ten producers are close to unpredictable: public commodity and earnings information is priced within days. The only effect that survived a true holdout is the one-month Chinese SHFE HRC lead on raw returns (+1.9% per SD on the holdout, p 0.06), a risk-reducing timing signal. The Stage 3 holdout (returns 2025-01 to 2026-10) is used.
- **Track A finished (2026-12-04): "consistent but unproven".**
  - HAR-X (HAR plus seven steel and macro features) had 5.8% lower QLIKE than HAR over 2024-01 to 2026-10 (p 0.15). In development it was 3% worse.
  - HAR beats EWMA clearly in both periods.
  - Volatility targeting adds nothing for the basket. The HRC tilt lowered risk in both periods.
  - Findings: `docs/findings/track_a.md`. The Track A test period is used.
- **Closed (2026-12-07).** `data/raw/` is frozen as of 2026-12-05 (the evidence behind Stages 0-3 and Track A). The daily refresh and its timer are retired. The live datasets (producer prices, inputs, factors, EDGAR, EDINET, Alpha Vantage consensus), their fetchers and a nightly refresh on GitHub Actions are in the shared repository `market-data`. No forward ledger (decision 2026-12-07).

## Later work (elsewhere)
- `free-data-strategies`: portfolio v1 (stopped in development) and v2 (ETF trend, test 2015-2026: not supported); conclusion in its `docs/findings/conclusion_2026-12.md`. Next research line there: insider buying (SEC Form 4).
- `market-data`: shared, append-only data for any project.

## Next steps
- None here. The study is closed; new work starts in `free-data-strategies` with data from `market-data`.

## Open items
- Korea fundamentals wait for an OpenDART key; MT and Japan margins deferred.
- Paid data only if a hypothesis is strong enough (for example a premium Alpha Vantage key for options and transcripts).
- GitHub Pro (private repos with branch protection) if it becomes worthwhile; both repos public for now.
