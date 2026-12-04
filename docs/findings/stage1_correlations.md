# Stage 1 findings: correlations

Moved from HANDOFF.md on 2026-12-04 without changes.

## Stage 1 findings (2026-12-02, weekly, 2015 to 2026)

- The market factor dominates: producers' weekly correlation with their regional index is 0.46 to 0.61.
- Iron ore is the only input linked to every region after removing the market: market-adjusted correlation +0.06 to +0.25 by producer, +0.14 to +0.21 by region, significant for 9 of 10 producers.
- HRC matters only in the US and EU (about +0.10 market-adjusted), and in the US it rose to about +0.26 in 2023-2026. Japan and Korea: about zero.
- Oil, coking coal and freight (added 2026-12-02): Brent is significant for 9 of 10 producers (about +0.17 in Japan and Korea, +0.08 to +0.11 in the US and EU). Dalian coking coal is significant for 9 of 10, strongest in Korea (+0.20); it was strong in 2015-2019 (+0.14 to +0.24) and Korea still shows +0.18 in 2023-2026. Warrior Met Coal (HCC) has the largest average (+0.27 in the US, up to +0.33 for MT), but it is a share price, so part of it is shared equity mood. BDRY freight is weak (+0.06 to +0.07, significant for 2 of 10).
- All the commodity links are positive, including oil and coking coal, which are costs. Weekly, these inputs move with steel shares as signs of demand and the industrial cycle, not as cost pressure.
- Gas and power: near zero overall. Henry Hub gas shows about +0.10 for MT, Salzgitter and thyssenkrupp; TTF is slightly negative for thyssenkrupp (-0.09).
- The links are unstable: the iron ore link was 0.3 to 0.45 in 2016-2019 and is near zero now; the US HRC link peaked near 0.5 in 2024-2025 and has faded.
- Lead-lag: little sign that last week's input move predicts this week's share return (most k > 0 bars inside the ±0.08 band). US and EU steel shares show a slight, borderline tendency to move 1-3 weeks before HRC futures (+0.06 to +0.08, at the edge of the band).
- Lead-lag for the new inputs: Dalian coking coal shows +0.13 at one week ahead for Japan (borderline); otherwise no input's previous-week move clearly leads.
- Dalian coking coal rolls: 7 jumps removed by size (`panel_quality.md`). The -13.5% move on 2025-07-28 is kept: it was a real limit-down day (close 1100.5 yuan) after five limit-up sessions and new DCE position limits (`keep` in `configs/panel.yaml`).
- Sims Ltd (scrap recycler share price, stand-in): significant for all 10 producers, market-adjusted +0.33 US, +0.25 EU, +0.22 Korea, +0.17 Japan (highest MT +0.38). Like HCC, much of this is likely shared metals-sector equity mood, so do not read it as a scrap-cost effect. No lead: previous-week Sims moves add nothing.
- Monthly (US scrap PPI, US steel PPI, World Bank iron ore; about 140 months): in the same month, scrap moves with steel shares only weakly (+0.02 to +0.10 by region, market-adjusted); iron ore is stronger (+0.19 to +0.23). The largest values are at k = -1: share returns line up with next month's scrap PPI change (+0.22 to +0.35) and steel PPI change. Part of this is timing (the PPI is priced around the 13th, so its change overlaps the second half of the share month), so a full one-month lead cannot be claimed from monthly data.
- Implication for Stage 2: model with the market factor included, allow time-varying betas, and expect small predictive power from commodity returns alone.
