# Decisions

Dated log of the decisions that shaped the research, newest first. One line each; the reasoning is in the findings or the PR. Add a line whenever the user decides something that changes a design, a rule or the data.

## 2026-12-07: study closed, data moved to market-data
- No forward ledger (user): the 2027-01 forecasts for HAR-X, HAR, the HRC-tilted basket and the HRC lead are not made; the steel effects stay unconfirmed.
- Live data, fetchers and the nightly refresh moved to the shared repository `market-data` (GitHub Actions); this repo's raw files were imported there byte for byte (except the Alpha Vantage price cross-check and the empty products file).
- `data/raw/` here is frozen as of 2026-12-05; `refresh_daily.sh` and the `steel-refresh` timer are retired; the fetchers stay as a record.

## 2026-12-04: second program, a portfolio of strategies
- Goal (user): find out whether free data, a laptop and AI can produce a good enough trading strategy. Task: a portfolio of independent, rules-based strategies ("sleeves") that together beat the market with acceptable risk, using free data only. Reason: Stages 0-3 and Track A found no reliable edge in predicting the ten steel producers.
- Benchmark: a 60/40 portfolio (60% equities, 40% bonds); the exact ETFs are fixed in the pre-registration.
- Leverage: up to 1.5x at portfolio level; unlevered results reported too.
- First sleeves: trend (time-series momentum), cross-asset relative momentum, carry and term structure. The commodity-to-equity lead (Track B) is not in the first set.
- Location: a new repo set up like this one. steel-share-price stays as the finished steel study plus its forward ledger.

## 2026-12-04: new program
- Track A test run once (2026-12-04): "consistent but unproven" (HAR-X 5.8% lower pooled QLIKE than HAR, p 0.15). By the pre-registered rule, HAR-X goes to the forward ledger with HAR alongside; the HAR-scaled basket with the HRC tilt is recorded too.
- CI: the `tests` job (pytest and ruff) is now a required check on `main` (ruleset `Protect_main`), next to `check_data`; CI runs Python 3.12 (#29). Reason: `tests` had failed unnoticed since #27 because only `check_data` was required.
- Track A pre-registration (`prereg/track_a.md`): primary test pooled across the ten producers (Diebold-Mariano on the monthly mean QLIKE, HAR-X vs the best baseline from development); the basket and each producer are secondary (Benjamini-Hochberg). Reason: the producers behave like about 2.2 independent series, and one series cannot detect a realistic gain in 34 test months.
- Track A drawdown event: a fall worse than -15% from peak to trough within the month, on adjusted daily closes.
- Track A volatility target: the expanding median of the basket's realised volatility; caps 1.0x and 1.5x.
- Track A release flag: EDGAR 8-K Item 2.02 for CLF, NUE, STLD; a hand-made calendar from investor-relations archives (`configs/release_calendar.yaml`, with a source for each date) for the other seven, collected before the model code.
- Track A data rules: Yang-Zhang on OHLC scaled by adj_close/close (Nippon Steel split 2025-09-29 and dividends); basket variance from daily equal-weight returns with a first-order autocovariance correction (non-synchronous closes); iron ore is the Dalian contract.
- Order: Track A (risk forecasting) first, then Track B (global metals and mining universe); Track C (options and text data) alongside.
- Track A test period: development 2017-2023, one-off test 2024-01 to 2026-10, then forward months. Accepted although those months' prices have been seen: no risk model has been fitted to them.
- Track B universe: all global metals and mining (steel, iron ore, copper, aluminium, zinc and nickel, precious metals, coal).
- Survivorship: N-PORT point-in-time membership from 2019; the bias before 2019 is disclosed, not removed.
- Paid data: one cheap paid tier allowed, but only once a hypothesis is strong enough.
- Options and futures: data only for now; trading only after paper trading, after Tracks A and B.
- Tracks B and C go in a separate repo, `metals-equity-research`, public for now (GitHub Pro if it becomes worthwhile). Raw files there: one CSV per ticker (or per series).
- Main workspace: Claude Code on the laptop, with approval prompts on.
- Daily refresh: systemd user timer instead of the scheduled Claude task.
- Pruning: `build_features.py` and `configs/features.yaml` removed (no script read `features.csv`); `fetch_products.py` out of the refresh. Raw data is not deleted; weak inputs (power, TTF, Henry Hub, BDRY) stay in the fetch but out of new feature sets.
- Finished stage scripts are frozen; new shared code goes in `lib/` with tests; every analysis run is logged in `experiments/trials.csv`.

## 2026-12-03
- Stage 3 holdout run once with the F3 and F2 average models (chosen by a rule stated before the holdout); both failed; the HRC lead kept its sign. Project judged at a dead end for return prediction; new research question next.
- Stage 3 design: holdout 2025-01 onward kept untouched until the end; two tiers (all 10 producers; fundamentals on the six covered); 1-month excess return primary, 3-month secondary; linear models plus constrained trees and their average.
- Step 3 (margins and earnings), US first: target EBITDA over trailing sales; release dates from SEC 8-K Item 2.02; inputs back-filled to 2007; CLF from its post-2020 steel business; H2 (implied next-quarter change at release) the primary returns test. MT and Japan deferred.
- Roadmap after Stage 2: steel economics, point-in-time fundamentals, margins and earnings, risk indicators, consensus snapshots, then Stage 3 at a monthly horizon. Korea fundamentals wait for an OpenDART key.
- Consensus: Alpha Vantage EARNINGS_ESTIMATES daily snapshots for the four US-listed tickers; Yahoo off by default (it refused scripted access; no bot-detection workarounds).

## 2026-12-02
- Oil, coking coal and freight added before moving past correlations; both coking-coal stand-ins kept (Dalian futures and Warrior Met Coal shares).
- Scrap: Sims Ltd shares as the daily stand-in; the US scrap PPI analysed monthly.

## 2026-11-30
- Raw data append-only with `retrieved_at`; gaps handled in feature scripts, never in raw files.
- Alpha Vantage free tier as a cross-check of recent prices (no adj_close); paid providers only after paper-trading experience.
- `main` protected by a ruleset (PR required, `check_data` must pass); repo public so the rules are enforced.
- Monthly publication lag 45 days as a default, to be monitored (later set per series in the panel).
