# Stage 2 findings: econometrics

Moved from HANDOFF.md on 2026-12-04 without changes.

## Stage 2 findings (2026-12-02, weekly, 2015 to 2026)

- **Inputs add little beyond the market.** Market and FX explain R² 0.21-0.38 of weekly returns; adding iron ore, HRC, Brent and Dalian coking coal raises it by 0.01-0.07 (core model). The inputs are jointly significant for 9 of 10 producers (thyssenkrupp p = 0.09).
- **Iron ore** is the broadest link: pooled betas 0.18-0.32 in every region, and the regional betas are not significantly different (p = 0.33). CLF has the largest (0.71; it mines iron ore).
- **HRC** matters in the US and EU only (pooled beta about 0.3; about 0.1 and -0.04 in Japan and Korea; regions differ, p = 0.03). Its beta is large relative to its correlation because HRC futures move little week to week.
- **Brent** has a small, uniform beta (about 0.06-0.08; regions equal, p = 0.97). **Dalian coking coal** is strongest in Korea (0.11) and the US (0.08); regions differ (p = 0.03).
- **FX:** a weaker won and a weaker euro go with lower steel shares (betas -0.6 to -0.9); a weaker yen goes with higher Japanese steel shares (+0.4 to +0.6).
- **Stand-ins (from 2018):** Sims (0.10-0.31) and Warrior Met Coal (up to 0.24) take over much of iron ore's role for US and EU producers, consistent with a shared metals-equity factor. BDRY adds nothing.
- **Betas are unstable:** the US iron ore beta fell from about 0.9 (2017) to below zero (2025-2026); the US HRC beta rose from about -0.8 (2020) to about 0.9-1.0 (2025-2026). Japan's HRC beta peaked near 0.9 in 2021.
- **No predictive power at weekly lags:** in Granger tests no input's past moves help predict any producer's return (0 of 10 at 1 and 4 lags, after Benjamini-Hochberg). The reverse holds for some: steel shares lead iron ore (2 of 10) and Sims (4 of 10, partly time-zone effects between US and Sydney trading).
- **No stable long-run equilibrium:** Engle-Granger finds cointegration for at most 1 of 10 producers in any specification. Johansen finds one vector for 5 of 10 in the six-variable system, but that can sit among the market and inputs rather than the steel price, so it is not evidence of a steel-price equilibrium.
- **VAR:** a one-standard-deviation input shock moves the regional steel return by about 0.3-1.5% cumulatively over 8 weeks, almost all of it in the same week (for US iron ore, 1.41% on impact of 1.49%). With the input ordered first, these responses include the part that runs through the market (Brent is correlated 0.33 with the market), so they are total effects, not market-adjusted ones.
- **Implications for Stage 3:** last week's commodity moves alone should not be expected to forecast returns. Candidates worth testing are time-varying exposures, the market and FX, and slower signals (monthly PPI changes, where steel shares appear to lead). Any model must beat a zero-return baseline out of sample.
