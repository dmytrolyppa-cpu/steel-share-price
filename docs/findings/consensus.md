# Consensus findings (US)

Moved from HANDOFF.md on 2026-12-04 without changes.

## Consensus findings (2026-12-03, US, quarterly, 2017-2026)

- **Data.** Alpha Vantage's estimates include past quarters back to Q2 2017 for NUE, STLD and CLF (38 quarters each), with a median of 7-9 analysts. They look like the last consensus before each release: reported revenue differs from them by a median 2.3-2.8% (absolute), almost never by zero. When Alpha Vantage fixed each value is not known; daily snapshots from 2026-12-03 will give point-in-time values from now on. Nine quarter-rows hold a 0.00 placeholder with zero analysts (mostly MT; STLD EPS for Q2 2022) and are treated as missing; that one STLD value alone made the EPS drift test look significant before the rule.
- **Validity check.** Revenue surprises move the share price on the release days: +1.7% per standard deviation of the surprise (t 2.3, Spearman 0.22, 95 releases). EPS surprises less clearly (t 0.5; winsorized 1.1), because reported EPS is GAAP while consensus is usually adjusted.
- **Revenue estimates run low.** Reported revenue exceeds consensus by 1.5-2.2% on average for all three producers.
- **Analysts do not lag HRC.** The quarter-on-quarter change in average HRC known at the period end does not predict the revenue surprise (A1: -0.4 percentage points per SD, t -1.1, 99 quarters; unshifted window t -0.4); the spread model's implied EBITDA change does not predict the EPS surprise (A3: t -1.2). Analysts already put the HRC move into their estimates.
- **No drift after surprises.** The post-release return (day +2 to two days before the next release) is unrelated to the revenue surprise (B1: t -0.1) or the EPS surprise (B2: t 0.0); smallest adjusted p 0.74.
- **Reading.** Together with the spread-model tests: spread information reaches both analysts' estimates and prices before the release, and the surprise that remains is priced on the release days. For the US mills, earnings news is not a source of delayed returns at quarterly frequency. Consensus remains useful as a feature (valuation on forward EPS, revision momentum once snapshots accumulate) for Stage 3.
