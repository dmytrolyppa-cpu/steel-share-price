# Status

As of 2026-12-04. Keep this file short: current state and next step only. Decisions go in `docs/DECISIONS.md`, results in `docs/findings/`.

## Where the research stands
- **Finished (2026-11-30 to 2026-12-03):** data pipeline; Stages 0-3; margins and consensus tests for the US producers. With free data, weekly and monthly returns of the ten producers are close to unpredictable: public commodity and earnings information is priced within days. The only effect that survived a true holdout is the one-month Chinese SHFE HRC lead on raw returns (+1.9% per SD on the holdout, p 0.06), a risk-reducing timing signal. The Stage 3 holdout (returns 2025-01 to 2026-10) is used.
- **Track A finished (2026-12-04): "consistent but unproven".**
  - HAR-X (HAR plus seven steel and macro features) had 5.8% lower QLIKE than HAR over 2024-01 to 2026-10 (p 0.15). In development it was 3% worse.
  - HAR beats EWMA clearly in both periods.
  - Volatility targeting adds nothing for the basket. The HRC tilt lowered risk in both periods.
  - Findings: `docs/findings/track_a.md`. The Track A test period is used.
- **Pipeline:** daily refresh on weekdays at 23:37 by a systemd user timer (from 2026-12-04; see `scripts/systemd/README.md`). Consensus snapshots accumulate from 2026-12-03, CME Turkish scrap futures from 2026-11.

## Current program (agreed 2026-12-04, second program)
- **Goal:** a portfolio of independent, rules-based strategies on free data that beats a 60/40 portfolio with acceptable risk. Leverage up to 1.5x.
- **First sleeves:** trend, cross-asset relative momentum, carry and term structure. They trade about 30-40 liquid US-listed ETFs with monthly signals.
- **Primary test:** the portfolio's alpha against 60/40. Development 2005-2014; test 2015-01 to 2026-10, run once; then forward months and paper trading.
- **Location:** a new repo (to be created). This repo keeps the steel study and its forward ledger.
- **On hold, pending the new program:** Track B (the commodity-to-equity lead, left out of the first sleeves) and Track C (options and EDGAR text). Any AI or LLM signal can only be tested on forward months, because models have read the past news.

## Next steps
1. Create the new repo with the same setup (rules, hooks, CI, ruleset, timer) and a shared `lib/`.
2. Write and commit its pre-registration (`/prereg`): ETF universe rule, 60/40 definition, sleeve rules with textbook parameters, power, placebos.
3. Forward ledger here: HAR-X and HAR (Track A), the HAR-scaled basket with the HRC tilt, and the HRC lead. The first forecasts, for 2027-01, are due by 2026-12-31.
4. Retire the scheduled Claude task once the systemd timer has run (first run 2026-12-04 23:37).

## Open items
- Korea fundamentals wait for an OpenDART key; MT and Japan margins deferred.
- Paid data only if a hypothesis is strong enough (for example a premium Alpha Vantage key for options and transcripts).
- GitHub Pro (private repos with branch protection) if it becomes worthwhile; both repos public for now.
