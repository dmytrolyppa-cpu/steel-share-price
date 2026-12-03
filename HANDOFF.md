# Steel share price data pipeline: handoff summary

As of 2026-12-03.

The pipeline fetches free market data for ten steel producers and their inputs, stores it append-only in the GitHub repo, and refreshes it on weekdays through a pull request. Stage 3 (monthly predictive models) is done: no model beats the simple baselines, and only the one-month Chinese HRC lead holds out of sample.

## Status (2026-11-30)

- **Data pipeline:** working. Prices, futures and ENTSO-E power refresh daily. Macro series (FRED) refresh once the User-Agent fix below is in place.
- **Gate:** `main` is protected by a ruleset (pull request required, `check_data` must pass, force pushes and deletions blocked). The repo is public, so GitHub enforces it.
- **Scheduled refresh:** runs `scripts/refresh_daily.sh` on weekdays at 23:37 Madrid time. The script opens a PR and merges it only if `check_data` passes.
- **Analysis:** Stage 1 done (2026-12-02): `stage1_correlations.py`. Findings below.
- **Stage 2:** done 2026-12-02 (`stage2_econometrics.py`, statsmodels and linearmodels). Findings below. Spot-checked against an independent numpy computation: factor betas and Newey-West errors, panel coefficients and a VAR impulse response match to four decimals.
- **Modelling:** Stage 0 done (2026-12-02): `build_panel.py` builds aligned daily and weekly return panels with a quality report, and `stationarity.py` runs ADF/KPSS. Stage 3 (predictive models) resumed 2026-12-03 at a monthly horizon: `build_monthly_features.py` and `stage3_models.py`; development run and the one-off holdout (2025-01 to 2026-10) done: both chosen models failed the holdout; the HRC lead on raw returns kept its sign (findings below).
- **Fundamentals (roadmap step 2, done for the US, ArcelorMittal and Japan, 2026-12-03):** fetchers for SEC EDGAR (NUE, STLD, CLF, MT) and EDINET (Nippon Steel, JFE) store facts as filed, dated by filing date, in `data/raw/fundamentals/`. `build_fundamentals.py` builds the point-in-time panel (periods, trailing twelve months, daily valuation ratios) for all six companies; Japanese IFRS debt and JFE capex are mapped to company extension elements. Fiscal 2024 revenue, net income and equity match the companies' published figures (checked against JFE's and Steel Dynamics' reports; the others agree with their reported totals). Korea waits for an OpenDART key. Dashboard section added (`export_fundamentals_dashboard.py`).
- **Margins and earnings (roadmap step 3, US done 2026-12-03; MT and Japan next):** `fetch_filings_edgar.py` (release dates from 8-K Item 2.02) and `margins_earnings.py`. Spread-implied earnings beat naive forecasts clearly out of sample, but they do not predict returns after results: the market already prices them. Findings below.
- **Consensus tests (step 3, second part, done 2026-12-03 for the US):** `consensus_tests.py`. Analysts do not lag HRC and there is no drift after consensus surprises. Findings below.
- **Risk indicators and consensus snapshots (roadmap steps 4 and 5, added 2026-12-03):** VIX, US high-yield spread, Baa spread and 10y-2y term spread from FRED in `fetch_inputs.py` and the panel; `fetch_consensus.py` saves analyst consensus daily (report only in the refresh), stored when a value changes: Alpha Vantage EARNINGS_ESTIMATES for NUE, STLD, CLF, MT (4 requests a day; its answer includes past quarters back to 2017). Yahoo is off by default: it refused the crumb from this computer on 2026-12-03 (HTTP 429 with the session cookie set, no consent page); getting past that would mean imitating a browser to defeat its bot detection, which we do not do. Alpha Vantage OVERVIEW is premium on this key. FRED's high-yield spread starts only 2023-12 (three-year limit); use the Baa spread for history.
- **Stage 2b:** done 2026-12-03 (`stage2b_steel_economics.py`, `stage2b_hrc_lead.py`). Chinese steel futures, margin spreads and US steel utilisation in the fetch and the panel. Findings below; one robust lead (Chinese HRC, one month). Dashboard section added.

## Roadmap (agreed 2026-12-03)

Stage 2 showed that weekly input moves are priced within the week, so a faster price series will not help. New data has to bring slower information (financial statements), expectations and positioning (sentiment), or a better measure of steel economics than raw input returns (margins). These work at 1-12 month horizons, so the target horizon moves to months.

1. **Steel economics (Stage 2b, done 2026-12-03).** Chinese steel and raw-material futures (SHFE HRC and rebar, DCE iron ore and coke), margin proxies (China blast-furnace margin, US HRC over iron ore, US steel PPI over scrap PPI) and US steel capacity utilisation and production (Fed G.17). Retest Stage 2 weekly; test whether margins and activity predict 1-, 3- and 6-month returns, in and out of sample.
2. **Point-in-time fundamentals panel (done 2026-12-03 for NUE, STLD, CLF, MT, Nippon Steel, JFE; Korea waits for an OpenDART key).** Quarterly financial statements dated by filing date: SEC EDGAR (NUE, STLD, CLF; MT files 20-F), OpenDART (POSCO, Hyundai Steel; free key), EDINET (Nippon Steel, JFE; free key). thyssenkrupp and Salzgitter: annual ESEF reports only. Features: P/B, EV/EBITDA, FCF yield, net debt/EBITDA, ROIC, margin trend, buyback yield, simple earnings surprise (versus the same quarter a year earlier). Reverse DCF / normalised value instead of a hand-built DCF.
3. **Margins and earnings (middle step; US done 2026-12-03, see findings).** Model each producer's reported margins and earnings from input prices and spreads (inputs -> spread -> earnings), before asking about share prices. Then test whether the market absorbs spread-implied earnings with a delay, for example whether the gap between spread-implied and reported earnings predicts returns after results. Needs step 2; can start with the three US producers from EDGAR.
4. **Market risk indicators** as regime controls: VIX, high-yield credit spread, term spread (FRED). Added 2026-12-03 (plus the Baa spread).
5. **Start saving consensus-estimate snapshots** (Yahoo, current consensus only, no history) so that a revision history builds up, as for the CME Turkish scrap futures. Started 2026-12-03 (`fetch_consensus.py`, daily in the refresh).
6. **Revisit Stage 3** (predictive models) with the new features, at a monthly horizon. Done 2026-12-03 (design and findings below).

Deferred: a full hand-built DCF, news text (GDELT), earnings-call transcripts, analyst revision history (paid).

**Stage 3 design (agreed 2026-12-03, monthly):** 1,430 producer-months (10 producers, 2015-01 to 2026-11). Target `y_excess_h1` (next month's log return minus beta x regional market, 36-month beta known at t), secondary `y_raw_h1` and `y_excess_h3`; same targets as Stage 2b. Nested feature sets, all known at the producer's last close of the month: F0 market and FX; F1 + own return, 12-1 momentum, 3-month volatility; F2 + 1-month returns of SHFE HRC and rebar, Dalian ore and coke, CME HRC and ore, SHFE HRC over 3 months, margin spreads (vs 12-month average, 3-month change); F3 + VIX, Baa spread, term spread (level on the last date before the month end, 1-month change); F4 + book-to-market, EBITDA/EV, earnings yield, net debt/EV, days since report. Left out: consensus (Alpha Vantage history has no fixing dates), the high-yield spread (from 2023-12), US capacity utilisation (revised; failed in Stage 2b), FCF yield and the year-on-year earnings change (gaps before 2019 left 13 training months; chosen before any results). Two tiers: F0-F3 on all 10; F3 vs F4 on the six with fundamentals; each tier on one common sample. Baselines zero, historical mean; benchmark = SHFE HRC 1-month return alone. Models ridge, elastic net (clipped at training 1st/99th percentiles, standardised, producer dummies), random forest and LightGBM (shallow), and their average. Expanding window, monthly refits, gap = horizon; hyperparameters chosen yearly on the last 24 months of the training window. Development forecasts 2020-01 to 2024-12; holdout 2025-01 on, run once with `--holdout` for the models put in `final_models`. Measures: out-of-sample R² vs zero and historical mean, MSE ratio to the benchmark, monthly rank IC, hit rate, Clark-West vs zero and vs the benchmark (Benjamini-Hochberg per family); portfolios: long/short top 3 vs bottom 3 (beta-hedged), long/flat on a positive forecast vs equal-weight buy and hold, 0/10/25 bps per side.

## Dashboard

- "Steel producers vs inputs: Stage 1 correlations and Stage 2 regressions" on claude.ai: https://claude.ai/artifact/8bYugeKiqZpPjUfY7ScC3T
- It shows saved result files, not live data. To refresh it after a rerun, run the export scripts (`export_stage1_dashboard.py`, `export_stage2_dashboard.py`, `export_stage2b_dashboard.py`, `export_fundamentals_dashboard.py`) and ask Claude to upload the new JSON files from `data/processed/stage1/dashboard/`, `data/processed/stage2/dashboard/`, `data/processed/stage2b/dashboard/` and `data/processed/fundamentals/dashboard/`.
- Sections: Stage 1 correlations, Stage 2 regressions, Stage 2b Chinese steel prices (weekly model, Granger, monthly predictors, the Chinese HRC lead and a timing rule), Fundamentals (latest valuation, profitability and balance-sheet ratios for the six covered producers, and their month-end history as known at the time). The Stage 2b and Fundamentals sections' scripts are separate files of the dashboard (`s2b.js`, `fund.js`).

## Working with Claude

- Claude can read and write files in this folder (through the Claude desktop app) but cannot run commands on this computer. Claude writes and tests code in its own workspace, the user runs it here, and Claude reads the outputs from `data/processed/`.
- Claude's workspace has no internet access and no statsmodels or linearmodels, so fetches and Stage 2+ code are first run on this computer.
- Uncommitted changes stop the scheduled refresh at 23:37 (`refresh_daily.sh` needs a clean working tree). Commit through a branch and pull request; `main` is protected. Add `sleep 30` before `gh pr checks --watch`, or the merge step can be skipped because no check has started yet.

## Repo and location

- GitHub: `dmytrolyppa-cpu/steel-share-price` (public)
- Local folder: `/home/dmytro/steel-share-price`
- Python environment: `.venv`, activated with `source .venv/bin/activate`. Dependencies are in `requirements.txt`: pandas, numpy, pyyaml.
- Secrets go in `.env` in the repo root (git-ignored, loaded by `common.py`):
  - `ENTSOE_TOKEN`: the two EU power series (set on the laptop)
  - `ALPHAVANTAGE_API_KEY`: the cross-check (set on the laptop)
  - `EDINET_API_KEY`: Japanese financial statements (set on the laptop, 2026-12-03)
  - `SEC_USER_AGENT`: name and contact email the SEC requires from automated clients (no key)
  - `OPENDART_API_KEY`: Korean financial statements (not yet)
  - The FRED series do not need a key. They use FRED's public CSV endpoint.
- Shell environment variables take priority over the file.
- `gh` (GitHub CLI) is installed and logged in on the laptop with the `repo` and `workflow` scopes. The refresh script needs it.

## Files

| File | Purpose |
| --- | --- |
| `scripts/refresh_daily.sh` | Daily refresh: creates a `refresh/<date>` branch, fetches (consensus snapshots report only), validates, builds, runs the cross-check (report only), opens a PR, and merges only if `check_data` passes |
| `.github/workflows/validate.yml` | GitHub check `check_data`: runs `check_data.py` on every PR to `main` |
| `scripts/fetch/common.py` | Shared helpers: append-only writes with `retrieved_at`, retries with backoff for HTTP 429, 5xx and network errors, the 30% failure threshold, the manifest writer, and the `.env` loader. Sends no custom User-Agent to FRED |
| `scripts/fetch/fetch_prices.py` | Yahoo Finance daily OHLC, adj_close and volume for 10 producers. Exit 2 if some fail, 3 if more than 30% fail |
| `scripts/fetch/fetch_fundamentals_edgar.py` | SEC XBRL company facts for NUE, STLD, CLF, MT: configured concepts, every period and filing, to `data/raw/fundamentals/edgar_facts.csv`; concept inventory and coverage in `data/processed/fundamentals/`. Needs `SEC_USER_AGENT` |
| `scripts/fetch/fetch_filings_edgar.py` | SEC submissions API: filing list (8-K with item numbers, 6-K, 10-Q, 10-K, 20-F, acceptance time) for NUE, STLD, CLF, MT to `data/raw/fundamentals/edgar_filings.csv`; summary in `data/processed/fundamentals/edgar_filings_summary.csv`. Needs `SEC_USER_AGENT`. Not in the daily refresh: run after each reporting season |
| `scripts/analysis/margins_earnings.py` | Roadmap step 3: EBITDA over trailing sales from period-average input prices (levels, changes, combo; lag chosen in each training window), out of sample against naive baselines, and returns after releases (H1-H3). Writes `data/processed/margins/` |
| `configs/margins.yaml` | Inputs, price and cost legs per producer, lags, minimum training window, returns windows |
| `scripts/fetch/fetch_fundamentals_edinet.py` | EDINET API v2 for Nippon Steel and JFE: annual, quarterly and semi-annual reports found in the filing windows (or `--all-days`), CSV version, numeric consolidated current-period facts to `data/raw/fundamentals/edinet_facts.csv`; document list and element inventory in `data/processed/fundamentals/`. Day lists and zips cached in `data/cache/edinet/` (git-ignored). Needs `EDINET_API_KEY` |
| `scripts/features/build_fundamentals.py` | Point-in-time fundamentals: single periods from year-to-date figures, trailing twelve months, first-reported values with filing dates, daily as-of figures and valuation ratios (market cap from the split-adjusted close and split-adjusted share counts). Writes `data/processed/fundamentals/` with a quality report |
| `configs/fundamentals.yaml` | Which producers come from which source, the EDGAR concepts kept (canonical items with candidate concepts), the EDINET filing windows, document types, taxonomies and contexts |
| `scripts/fetch/fetch_inputs.py` | FRED, Yahoo futures, Sina (Chinese futures) and ENTSO-E day-ahead power series. Same exit codes (open-interest series not counted for the 30% rule). `--only name1,name2` fetches selected series, for trying a new one |
| `scripts/fetch/fetch_consensus.py` | Yahoo quoteSummary (session cookie and crumb, never printed): EPS and revenue estimates, EPS trend and revisions, price targets, recommendations and next earnings date for the 10 producers, to `data/raw/consensus/consensus_yahoo.csv` (only with `--source yahoo`; refused since 2026-12-03); default Alpha Vantage EARNINGS_ESTIMATES for the four US-listed tickers (4 requests a day) to `consensus_alphavantage.csv`; a row only when a value changes. `--source`, `--only`, `--diagnose` (Yahoo session steps, no values). Report only in `refresh_daily.sh` |
| `scripts/features/build_monthly_features.py` | Stage 3 feature table: Stage 2b monthly panel (targets, steel features) plus market and FX, own history, input returns, regime levels and changes, valuation ratios; all known at the producer's last close of the month. Writes `data/processed/stage3/monthly_features.csv` and `features_quality.md` |
| `scripts/analysis/stage3_models.py` | Stage 3 models: baselines, HRC benchmark, ridge, elastic net, random forest, LightGBM, average; expanding-window monthly refits; development 2020-2024; `--holdout` once at the end. Writes `data/processed/stage3/` |
| `configs/stage3.yaml` | Stage 3 targets, periods, feature sets, tiers, model grids, portfolio settings, `final_models` for the holdout |
| `scripts/analysis/consensus_tests.py` | Step 3 against analyst consensus: revenue and EPS surprises per US quarter from 2017, tests of HRC changes against surprises (do analysts lag?) and of post-release drift after surprises. Needs `margins_earnings.py` outputs. Writes `data/processed/margins/consensus_*` |
| `scripts/fetch/fetch_factors.py` | FX (Fed H.10 via FRED, plus Yahoo cross-check) and regional indices (Yahoo) into `data/raw/factors/factors_daily.csv`. Yahoo bars dated in exchange time. Same exit codes |
| `scripts/validate/compare_fx.py` | Compares Yahoo FX with H.10, flags differences over 1.5% and a one-day dating shift. Writes `data/processed/fx_crosscheck_report.csv`. Report only |
| `scripts/fetch/fetch_products.py` | Placeholder. No free product source is configured |
| `scripts/fetch/fetch_crosscheck_alphavantage.py` | Alpha Vantage last 100 trading days, unadjusted closes, for 4 verified tickers. Report only in the pipeline |
| `scripts/validate/check_data.py` | Checks duplicates, bad values, price consistency, stale series, gaps and the cross-check file. Exits 1 on errors |
| `scripts/validate/compare_sources.py` | Compares Yahoo and Alpha Vantage closes and writes `data/processed/crosscheck_report.csv`. Report only |
| `data/raw/prices/crosscheck_alphavantage_daily.csv` | Append-only cross-check closes. No adj_close |
| `scripts/features/build_features.py` | Builds `data/processed/features.csv` from the latest version of each row |
| `configs/features.yaml` | Universe, lookbacks, fill limit and publication lag (currently 45 days for all monthly series) |
| `scripts/features/build_panel.py` | Stage 0 panel: `panel_daily.csv`, `panel_weekly.csv`, `panel_quality.md` in `data/processed/`. Own-calendar returns, as-of alignment in UTC (overlap and known), roll-jump removal, power re-dated, FX and market controls, per-series monthly lags |
| `scripts/analysis/stationarity.py` | ADF and KPSS on the daily panel (numpy only). Writes `data/processed/stationarity.md` |
| `scripts/analysis/stage1_correlations.py` | Stage 1: full-sample, market-adjusted, rolling 52-week, lead-lag and sub-period correlations. Writes `data/processed/stage1/` |
| `scripts/analysis/export_stage1_dashboard.py` | Writes the Stage 1 results as JSON (with the code attached) for the Stage 1 dashboard |
| `scripts/analysis/stage2_econometrics.py` | Stage 2: factor models (HAC), pooled panel by region, rolling betas, Granger, cointegration, VAR impulse responses. Writes `data/processed/stage2/` |
| `scripts/analysis/export_stage2_dashboard.py` | Writes the Stage 2 results as JSON (with the code attached) for the dashboard's Stage 2 section |
| `scripts/analysis/stage2b_hrc_lead.py` | Stage 2b follow-up: robustness of the Chinese HRC one-month lead (periods, regions, controls, producers, weekly windows, other inputs, timing within the month, a timing rule with costs). Writes `data/processed/stage2b/hrc_lead*` |
| `scripts/analysis/export_stage2b_dashboard.py` | Writes the Stage 2b results as JSON (with the code attached) for the dashboard's Stage 2b section |
| `scripts/analysis/export_fundamentals_dashboard.py` | Writes the month-end and latest fundamentals ratios as JSON (with the code attached) for the dashboard's Fundamentals section. Writes `data/processed/fundamentals/dashboard/` |
| `scripts/analysis/stage2b_steel_economics.py` | Stage 2b: Chinese steel futures in the weekly factor model and Granger tests; monthly predictive regressions (margins, Chinese futures, US steel activity) in and out of sample. numpy, pandas and scipy only. Writes `data/processed/stage2b/` |
| `requirements-analysis.txt` | Optional analysis packages (matplotlib, scipy, statsmodels, linearmodels, scikit-learn, lightgbm). Not used by CI |
| `configs/panel.yaml` | Producer closes, input as-of times, roll windows, max ages, monthly lags, spreads (margin proxies), weekly anchor |
| `configs/validation.yaml` | Exceptions to the close-within-high/low rule, one entry per known bad raw row, with a reason. Currently 2 entries |
| `data/raw/` | Append-only source data: prices, inputs, products, factors |
| `data/MANIFEST.md` | Generated. Sources, row counts, date ranges and checksums |
| `README.md` | Structure, conventions, missing-value decision, refresh steps |
| `.gitignore` | Excludes `.venv`, `.env` and `data/processed/` |

## Data rules

- Raw files are append-only. A row is added only when its key is new or its values changed.
- Every appended row carries `retrieved_at`. When a dividend restates adj_close, the changed rows are appended as new versions. Readers take the latest version per key.
- Raw files are never filled or edited by hand. Gaps stay as they are.
- Gap handling is in `build_features.py`, as set out in the README:
  1. Prices and daily inputs: forward-fill up to 5 days, with a flag column.
  2. Monthly inputs: shifted by the publication lag, then forward-filled.
  3. Target (next-period return): never filled. Rows where it is missing are dropped.
  4. Before the first observation: the row is dropped.

## Sources and frequency

| Series | Source | Frequency | Unit |
| --- | --- | --- | --- |
| Producer prices (10 tickers) | Yahoo Finance | Daily | Local currency |
| Producer closes, cross-check (4 tickers, last 100 days) | Alpha Vantage TIME_SERIES_DAILY, free key | Daily | Unadjusted close, USD for NUE, STLD, CLF, MT |
| Henry Hub spot gas | FRED (DHHNGSP) | Daily | USD/MMBtu |
| CME US HRC futures | Yahoo (HRC=F) | Daily | USD/short ton |
| Iron ore futures | Yahoo (TIO=F) | Daily | USD/dmt |
| TTF gas futures | Yahoo (TTF=F) | Daily | EUR/MWh |
| Henry Hub futures | Yahoo (NG=F) | Daily | USD/MMBtu |
| Germany-Luxembourg and France day-ahead power | ENTSO-E | Daily | EUR/MWh |
| US steel mill products PPI | FRED (WPU1017) | Monthly | Index 1982=100 |
| Europe gas import price | FRED (PNGASEUUSDM) | Monthly | USD/MMBtu |
| Japan LNG import price | FRED (PNGASJPUSDM) | Monthly | USD/MMBtu |
| Iron ore 62% Fe spot | FRED (PIORECRUSDM) | Monthly | USD/dmt |
| HMS 80/20 ferrous scrap, CFR Turkey | Yahoo (FSF=F), CME futures | Latest day only (no history from Yahoo); kept to build history | USD/t |
| Scrap, recycler (stand-in) | Yahoo, Sims Ltd (SGM.AX), adjusted close, dated in Sydney time | Daily | AUD |
| US iron and steel scrap PPI | FRED (WPU1012) | Monthly | Index 1982=100 |
| Brent and WTI crude spot | FRED (DCOILBRENTEU, DCOILWTICO; EIA) | Daily, posted a few days late | USD/bbl |
| Coking coal, China (stand-in) | Sina Finance, DCE main contract JM0: close and open interest | Daily | CNY/t; contracts |
| Coking coal, miner (stand-in) | Yahoo, Warrior Met Coal (HCC), adjusted close | Daily, from 2017-04 | USD |
| Dry-bulk freight (stand-in) | Yahoo, BDRY ETF, adjusted close | Daily, from 2018-03 | USD |
| China HRC and rebar futures | Sina Finance, SHFE main contracts HC0 and RB0: close and open interest | Daily | CNY/t; contracts |
| China iron ore and coke futures | Sina Finance, DCE main contracts I0 and J0: close and open interest | Daily | CNY/t; contracts |
| US capacity utilisation and industrial production, iron and steel products | FRED (CAPUTLG3311A2S, IPG3311A2S; Fed G.17) | Monthly, revised | Percent; index 2017=100 |
| Company financial statements, US producers and MT | SEC EDGAR XBRL company facts (10-K, 10-Q; MT 20-F annual and 6-K half-year from 2018) | Quarterly (MT half-yearly), as filed | Reporting currency |
| SEC filing list (release dates) | SEC EDGAR submissions API | Per filing | Form, filing date, 8-K items, acceptance time |
| Company financial statements, Nippon Steel and JFE | EDINET API v2, CSV version of annual, quarterly (to Oct-Dec 2023) and semi-annual (from Apr-Sep 2024) reports | Quarterly, then half-yearly, as filed | JPY |
| Steel products outside China and the CME HRC future (rebar, billets, slabs, pig iron) | None yet | n/a | n/a |
| USD/KRW, USD/JPY, EUR/USD (primary) | FRED, Fed H.10 (DEXKOUS, DEXJPUS, DEXUSEU) | Daily, published weekly | KRW/USD, JPY/USD, USD/EUR |
| USD/KRW, USD/JPY, EUR/USD (cross-check) | Yahoo (KRW=X, JPY=X, EURUSD=X) | Daily | Same as H.10 |
| VIX, US high-yield OAS, Baa minus 10-year, 10-year minus 2-year | FRED (VIXCLS, BAMLH0A0HYM2, BAA10Y, T10Y2Y) | Daily, posted a day or two late | Index points; percent |
| Analyst consensus (EPS and revenue estimates, revisions, price targets, recommendations, next earnings date) | Yahoo quoteSummary (unofficial, cookie and crumb) | Daily snapshot, stored on change, from 2026-12-03 | Reporting currency; counts |
| Analyst consensus, US-listed (EPS and revenue estimates with 7-90-day-ago values and revisions; past quarters from 2017) | Alpha Vantage EARNINGS_ESTIMATES (free key) | Daily snapshot, stored on change, from 2026-12-03 | USD; counts |
| Regional indices | Yahoo (^GSPC, ^STOXX, ^STOXX50E, ^N225, ^KS11) | Daily | Index points, price index |

Coking coal and freight have no free benchmark; see the stand-ins above and "Known gaps and risks".

## Publication lags (monthly FRED series)

Measured as the first-of-month observation date to the release date, from one observed release each:

| Series | Observation | Released | Observed lag | Configured lag |
| --- | --- | --- | --- | --- |
| WPU1017 | 2026-10-01 | 2026-11-13 | 43 days | 45 days |
| PNGASEUUSDM, PNGASJPUSDM, PIORECRUSDM | 2026-09-01 | 2026-10-22 | 51 days | 45 days (55 in the panel) |
| CAPUTLG3311A2S, IPG3311A2S (G.17) | 2026-02-01 | 2026-03-16 | 43 days (52 for Nov 2025, delayed) | 50 days in the panel |

At 45 days, the three September-release series are treated as available six days before publication. This is look-ahead bias for any model trained on them. The decision for now is to keep 45 days and monitor. Before modelling, check earlier months on ALFRED to see whether the 51-day gap repeats, and if so set a per-series lag in `configs/features.yaml` (for example 55 days for those three).

## Scheduled task

- Name: Steel data daily refresh
- ID: `trig_015en94LKwSetdY8osD1PpHg`
- Schedule: Monday to Friday at 23:37, Europe/Madrid
- Runs on this computer. The Claude desktop app must be open and the computer awake.
- Steps: runs `bash scripts/refresh_daily.sh` in the repo, then reports the result: rows appended, failures, warnings, cross-check mismatches, and whether the PR merged.
- The task instructions say what to do after a stop: report the STOP line and the FAIL or ERROR lines. Never force a push, never edit raw files.

## Git and branch protection

- Work on `main` happens through pull requests. Direct pushes are rejected by the ruleset.
- The PR check is `check_data`, from `.github/workflows/validate.yml`.
- Force pushes and branch deletions are blocked on `main`.
- Refresh branches are named `refresh/<date>` and are deleted after merge.
- The token used for git pushes needs the `workflow` scope to change `.github/workflows/`.

## Change log

| Date | Change |
| --- | --- |
| 2026-12-03 | Stage 3 holdout run once (2025-01 to 2026-10) and recorded |
| 2026-12-03 | Stage 3 development findings recorded; `final_models` set (F3 avg and F2 avg, primary target) for the one-off holdout |
| 2026-12-03 | Stage 3 resumed (monthly): `build_monthly_features.py`, `stage3_models.py`, `configs/stage3.yaml`; design recorded |
| 2026-12-03 | `consensus_tests.py` and findings; `fetch_consensus.py` defaults to Alpha Vantage EARNINGS_ESTIMATES only (Yahoo with `--source yahoo`; OVERVIEW dropped, premium) |
| 2026-12-03 | Consensus: Yahoo refused the crumb (HTTP 429), so `fetch_consensus.py` gets `--diagnose`, no retries on a refused crumb, a wider consent-page check, and Alpha Vantage as a second source (`consensus_alphavantage.csv`, in the manifest and the validator). Risk indicators fetched: VIX, Baa spread and term spread from 2015; high-yield spread from 2023-12 only |
| 2026-12-03 | Roadmap steps 4 and 5: FRED risk indicators (`vix`, `us_hy_oas`, `us_baa_10y`, `us_term_10y2y`) in `fetch_inputs.py` and `configs/panel.yaml`; `fetch_consensus.py` and raw file `data/raw/consensus/consensus_yahoo.csv` (manifest, validator, report-only step in `refresh_daily.sh`); `append_rows` takes `ignore` columns (stored, not compared) |
| 2026-12-03 | Step 3 US findings recorded; `release_overrides` in `configs/margins.yaml` for two results 8-Ks that EDGAR does not tag as Item 2.02 (NUE Q2 2019, STLD Q4 2018; both read at the source) |
| 2026-12-03 | Roadmap step 3 started: `fetch_filings_edgar.py` (raw file `data/raw/fundamentals/edgar_filings.csv`, in the manifest and the validator), `margins_earnings.py`, `configs/margins.yaml`; FRED steel and scrap PPIs, World Bank iron ore, CME HRC and iron ore futures refetched from 2007 (raw rows before 2015 added; the panel still starts in 2015) |
| 2026-12-03 | Fundamentals dashboard section (`export_fundamentals_dashboard.py`, dashboard file `fund.js`); JFE dividends: two more candidate elements in `configs/fundamentals.yaml` (dividends to owners of the parent, IFRS and JGAAP) |
| 2026-12-03 | `build_fundamentals.py` and the `panel` section of `configs/fundamentals.yaml`; EDINET fetcher keeps company extension elements; EDGAR concepts added (STLD net income available to common, MT revenue from contracts with customers and treasury share purchases); README corrected: `close` is split-adjusted |
| 2026-12-03 | Fundamentals fetchers: `fetch_fundamentals_edgar.py`, `fetch_fundamentals_edinet.py`, `configs/fundamentals.yaml`; raw files `data/raw/fundamentals/edgar_facts.csv` and `edinet_facts.csv` (filing-dated facts); `http_get` takes optional headers; validator checks the fundamentals files; `data/cache/` git-ignored |
| 2026-12-03 | Stage 2b closed: `keep` dates for Chinese HRC and rebar (2016-05-09 HRC, 2020-02-03, 2024-09-30), `stage2b_hrc_lead.py` (robustness of the Chinese HRC lead, timing rule), `export_stage2b_dashboard.py` and a Stage 2b dashboard section; findings recorded |
| 2026-12-03 | Stage 3 paused; roadmap recorded (steel economics, fundamentals, margins and earnings, risk indicators, consensus snapshots, then Stage 3 at a monthly horizon) |
| 2026-12-03 | Stage 2b: SHFE HRC and rebar, DCE iron ore and coke (Sina, close and open interest) and Fed G.17 steel utilisation and production added to `fetch_inputs.py` (with `--only`); panel gets the four futures (size-based rolls) and `spread_series` levels (China HRC and rebar margins, US HRC over iron ore); `stage2b_steel_economics.py` |
| 2026-12-02 | Stage 2 section added to the dashboard (`export_stage2_dashboard.py`); dashboard and working notes recorded in HANDOFF |
| 2026-12-02 | Stage 2 run and checked; findings recorded |
| 2026-12-02 | Stage 2 script added; analysis packages installed in `.venv` (statsmodels 0.15.0, linearmodels 7.1, scipy 1.18.1, scikit-learn 1.9.1, lightgbm 4.7.0) |
| 2026-12-02 | Stage 1 rerun with Sims and the monthly part; dashboard shows Sims and a monthly section |
| 2026-12-02 | Scrap reworked: Yahoo has no FSF=F history, so Sims Ltd (SGM.AX, Sydney-time dating) is the daily stand-in and the US scrap PPI is analysed monthly (`corr_monthly.csv`, lags -2 to +2). FSF=F kept to accumulate history, not in the panel. `build_panel.py` skips a series with no usable rows instead of failing |
| 2026-12-02 | French day-ahead power now fetches; added to the panel like German power |
| 2026-12-02 | Scrap added: CME HMS 80/20 CFR Turkey futures (Yahoo FSF=F, daily) and US iron and steel scrap PPI (FRED WPU1012, monthly, 45-day lag). Stage 1 covers the daily series |
| 2026-12-02 | `keep` list for roll rules (dates checked as real moves); DCE 2025-07-28 kept. Stage 1 rerun with the new inputs; dashboard updated |
| 2026-12-02 | Inputs added: Brent and WTI spot (FRED), Dalian coking coal main contract close and open interest (Sina), Warrior Met Coal and BDRY adjusted closes (Yahoo). Panel: roll rule by size for DCE (`side: any`), `drop_nonpositive` for WTI. Stage 1 covers Brent, both coking-coal stand-ins and BDRY |
| 2026-12-02 | Stage 1 correlations: `stage1_correlations.py`, `export_stage1_dashboard.py`, `requirements-analysis.txt`. Dashboard "Steel producers vs inputs: Stage 1 correlations" on claude.ai |
| 2026-12-02 | Stage 0 panel: `build_panel.py`, `configs/panel.yaml`, `stationarity.py`. Panel runs in the daily refresh as report only. Monthly lags in the panel: 45 days PPI, 55 days World Bank series |
| 2026-12-02 | `compare_fx.py` aligns each H.10 date with the next Yahoo date (Yahoo FX value dated D is the start-of-D rate). Futures and index dating checked: no shift |
| 2026-12-02 | FX (H.10 primary, Yahoo cross-check) and regional indices added: `fetch_factors.py`, `compare_fx.py`, factors file in the validator (positive values, 12-day staleness allowance for H.10), manifest and daily refresh |
| 2026-11-30 | Yahoo fetch hardened: retries with backoff, exit 3 on more than 30% failures |
| 2026-11-30 | Alpha Vantage cross-check added as a separate raw file, no adj_close, report only |
| 2026-11-30 | Comparison report `compare_sources.py` added. First run: 396 overlapping closes, 0 mismatches at 0.5% |
| 2026-11-30 | Validation exception list added for 2 known bad rows (`configs/validation.yaml`) |
| 2026-11-30 | `.env` loader added in `common.py` (keys no longer read from the shell only) |
| 2026-11-30 | FRED fetch changed to the public CSV endpoint. Custom User-Agent removed for FRED, because FRED stalled on it |
| 2026-11-30 | Branch protection ruleset on `main`: PR required, `check_data` required, force pushes blocked. Repo made public so the rules are enforced |
| 2026-11-30 | `scripts/refresh_daily.sh` and `validate.yml` added. Scheduled task now runs the script and opens a PR |
| 2026-11-30 | Observed publication lags recorded. Global lag kept at 45 days |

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

## Stage 2b findings (2026-12-03, 2015 to 2026)

- **Data.** The four Chinese futures fetch from 2015 with plausible ranges (HRC 1,691-6,683 CNY/t, iron ore 284-1,337, coke 607-4,402). Three size-based "contract switches" were real market moves (every Chinese contract moved together, open interest steady) and are now in `keep`: HRC 2016-05-09, HRC and rebar 2020-02-03 and 2024-09-30. The paired 2015 iron ore and coke jumps are bad prints (open interest collapses and recovers) and stay removed. Other removed jumps (HRC 2016-03-09 and 2020-03-30; rebar 2018-11-28 and 2019-08-26) look like contract switches.
- **Same week, Chinese HRC is a real factor:** beta significant for all 10 producers (+0.11 to +0.40; MT +0.40, CLF +0.34, POSCO +0.25), adding 0.3-2.4 points of R² over the Stage 2 core model; it is significant in Japan and Korea, where CME HRC is not. HRC with Dalian iron ore and coke is jointly significant for 7 of 10.
- **Past weekly moves still predict nothing:** Granger 0 of 10 for each Chinese future and for spread changes, both directions.
- **Margins do not predict returns:** the China HRC and rebar margins, US HRC over iron ore and the US steel over scrap PPI ratio (levels, deviations from a 12-month average, 3-month changes) have no out-of-sample power at 1, 3 or 6 months. The margin channel is left for the earnings step (roadmap step 3).
- **US capacity utilisation:** high utilisation goes with weak returns over 6 months in sample (-11.6% per standard deviation, t -5.2), but the effect comes from 2015-2019 and the COVID swing, is flat since 2021 (t -0.6) and fails out of sample against the market. Not relied on.
- **One robust lead: Chinese HRC over a month predicts steel shares the next month.** One standard deviation more HRC return in month t goes with +2.48% share return in month t+1 (t 4.1, 142 months; Benjamini-Hochberg adjusted p 0.002 across 21 predictors). Out of sample from 2020 it beats each producer's historical mean: R² +3.5%, Clark-West p 0.0015, adjusted 0.03, the only predictor to pass. Against the market (excess return) it is smaller: +1.1% (t 2.0), out-of-sample R² +1.2% (Clark-West p 0.02, not significant after adjustment).
- **Robustness (`stage2b_hrc_lead.py`):** 2015-2019 +2.25% (t 2.4), 2020-2022 +3.96% (t 3.3), 2023-2026 +1.47% (t 1.6, weaker); without 2020 +2.31% (t 3.7). Significant in the US, EU and Japan, not Korea (+0.95%, t 1.3); for 7 of 10 producers alone at 5% (thyssenkrupp at 10%; not the two Korean ones). Controlling for the share's own last month, which reverses (-1.6%), makes it stronger (+3.0%, t 4.6). It barely predicts the market (+0.6%, t 1.8), so it is mostly steel-specific. On weekly windows the t-statistics are about 2 to 2.8 for 1-8 weeks of HRC against the next 1-8 weeks; non-overlapping 4-week windows are positive for all four starting weeks and significant for three. Of ten inputs tested the same way, only Chinese HRC passes the correction (rebar next; CME HRC weaker; iron ore, coke, coking coal, Brent nothing). Both halves of month t contribute, and the move comes mostly after the first 5 trading days of month t+1 (+1.92%, t 3.4, against +0.56%, t 1.3), so it is not a time-zone artefact.
- **As a timing rule** (no fitted parameters; equal weight, local currency, monthly): long when HRC rose, else flat has a Sharpe ratio of 0.93 at 10 bps per side against 0.51 for buy and hold, with a worst drawdown of -31% against -62% and about 5 position changes a year; it beats buy and hold in each period (0.48 vs 0.23, 1.49 vs 0.63, 1.00 vs 0.72). Market-hedged long/short: Sharpe 0.49 at 10 bps, about zero in 2015-2019 at 25 bps.
- **Caveats:** the signal was found in Stage 2b and then checked on the same data, so the out-of-sample test from 2020 is the cleanest evidence; it is weaker since 2023; strategy figures are before taxes, short-borrowing costs and market impact, and in local currency.
- **Implications:** the one-month Chinese HRC return is the first feature worth carrying into Stage 3 (monthly horizon). Margins should be tested against earnings, not returns.

## Margins and earnings findings (2026-12-03, US, quarterly)

- **Data.** Release dates (8-K Item 2.02) found for 73 of 74 Nucor quarters, 70 of 72 Steel Dynamics and all 74 Cleveland-Cliffs quarters since 2007; two were mis-tagged at EDGAR and are now in `release_overrides`; one STLD 2008 quarter keeps its 10-K date. Releases come a median 19 (NUE), 22 (STLD) and 27 (CLF) days after the quarter end, 20, 19 and 1 days before the 10-Q/10-K. CME HRC history on Yahoo starts 2008-10-20; the FRED PPIs now start 2007-01. Targets start 2010 (NUE and STLD: first XBRL operating income) and 2022 Q1 (CLF). 2009-2011 values come from later XBRL filings, so they are dated by the release, not by the XBRL filing.
- **Earnings are predictable from input prices.** Primary model (CME HRC and US scrap PPI, mean of the levels and changes forms), forecast at the period end, 97 quarters of NUE and STLD from Q3 2014: out-of-sample R² +0.48 against "same as last quarter" (Diebold-Mariano p 0.002), +0.83 against the same quarter a year earlier, +0.49 against an AR(1); mean absolute error 30% lower than last quarter's value. Nucor +0.55 (p 0.06), Steel Dynamics +0.44 (p 0.006). Forecast at the previous release, about three weeks into the quarter, it is as good or better: +0.56 (p < 0.001), probably because realised prices lag spot HRC (contract sales), so the price known early in the quarter is a good guide. CLF: +0.59 on only 6 quarters (p 0.06), indicative only.
- **The daily HRC price matters.** With the monthly steel PPI as the price leg the levels form fails (R² -0.47 against last quarter) and the changes form is weaker (+0.35). The forecasts catch the 2021 rise and the 2022 fall a quarter ahead of "last quarter", but overshoot the 2021 peak.
- **The market does not absorb the implied earnings with a delay.** H2 (primary): the implied change in EBITDA for the next quarter at a release, as a share of market cap, has no relation to the excess return over the following ~60 trading days: slope -0.8% per standard deviation of the signal (95% interval -6.6% to +4.9%), t -0.3, 90 releases in 43 quarters, Spearman -0.02, hit rate 52%. H1 (implied change at the period end against the return through the release): -0.2% per SD, t -0.1. H3 (reported minus implied at the release, then drift): -2.2% per SD, t -1.1. None of the 13 tests in the family comes near significance after Benjamini-Hochberg (smallest adjusted p 0.81); the PPI-based variants are no different.
- **Reading.** CME HRC is public daily and the analysts who cover these mills model the same spread, so spread-implied earnings are priced by the release; this agrees with Stage 2 (input moves priced within the week) and Stage 2b (margin levels do not predict returns). The test rules out large effects (beyond about ±6% over the following quarter per SD), not small ones, and the surprise is measured against the spread model, not against consensus estimates, which we do not have.
- **Implications.** Spread-implied earnings are a good fundamental estimate (useful for valuation features in Stage 3, for example implied EV/EBITDA) but not a return signal for the US mills at quarterly frequency. MT (half-yearly, no European HRC price) and Japan (contract prices set half-yearly, release dates not in EDINET) remain; there a slower pass-through could leave more room for a delay.

## Consensus findings (2026-12-03, US, quarterly, 2017-2026)

- **Data.** Alpha Vantage's estimates include past quarters back to Q2 2017 for NUE, STLD and CLF (38 quarters each), with a median of 7-9 analysts. They look like the last consensus before each release: reported revenue differs from them by a median 2.3-2.8% (absolute), almost never by zero. When Alpha Vantage fixed each value is not known; daily snapshots from 2026-12-03 will give point-in-time values from now on. Nine quarter-rows hold a 0.00 placeholder with zero analysts (mostly MT; STLD EPS for Q2 2022) and are treated as missing; that one STLD value alone made the EPS drift test look significant before the rule.
- **Validity check.** Revenue surprises move the share price on the release days: +1.7% per standard deviation of the surprise (t 2.3, Spearman 0.22, 95 releases). EPS surprises less clearly (t 0.5; winsorized 1.1), because reported EPS is GAAP while consensus is usually adjusted.
- **Revenue estimates run low.** Reported revenue exceeds consensus by 1.5-2.2% on average for all three producers.
- **Analysts do not lag HRC.** The quarter-on-quarter change in average HRC known at the period end does not predict the revenue surprise (A1: -0.4 percentage points per SD, t -1.1, 99 quarters; unshifted window t -0.4); the spread model's implied EBITDA change does not predict the EPS surprise (A3: t -1.2). Analysts already put the HRC move into their estimates.
- **No drift after surprises.** The post-release return (day +2 to two days before the next release) is unrelated to the revenue surprise (B1: t -0.1) or the EPS surprise (B2: t 0.0); smallest adjusted p 0.74.
- **Reading.** Together with the spread-model tests: spread information reaches both analysts' estimates and prices before the release, and the surprise that remains is priced on the release days. For the US mills, earnings news is not a source of delayed returns at quarterly frequency. Consensus remains useful as a feature (valuation on forward EPS, revision momentum once snapshots accumulate) for Stage 3.

## Stage 3 development findings (2026-12-03, monthly, forecasts 2020-01 to 2024-12)

- **Run.** All models including LightGBM, no errors; 600 forecasts per variant in tier "all" (10 producers x 60 months), 346 in the fundamentals tier (six producers). The feature table was reproduced exactly in Claude's workspace, and the metrics and portfolio arithmetic were recomputed independently.
- **Primary target (excess return, 1 month): nothing beats zero.** Out-of-sample R-squared against zero is -1% to -5% for every model and feature set (best about -1%: F1 elastic net, F3 random forest; LightGBM worst at -3% to -5%). No Clark-West test survives Benjamini-Hochberg (smallest adjusted p 0.66 against zero, 0.91 against the benchmark).
- **Raw returns (1 month): the HRC lead alone is the best forecast.** Benchmark R-squared +3.9% (Clark-West p 0.017) in tier "all" and +6.3% (p 0.008) on the six producers; some tree models reach +1% to +4% but all have a higher error than the benchmark.
- **3 months: zero is best** (the HRC benchmark is -8% against zero).
- **Ranking across producers is weak.** With the steel features the elastic net's monthly rank correlation is about 0.12 (t 1.3-1.5); with valuation added 0.18 (t 2.0) on six producers, one of many correlations computed, so not reliable. Valuation ratios (tier "fundamentals", F4) add nothing over F3.
- **Portfolios (10 bps per side; equal-weight buy and hold Sharpe 0.27, drawdown -41%):** long/flat on the F3 average model Sharpe 0.74 (drawdown -9%, in the market 24% of months); long/flat on the HRC benchmark 0.54 (drawdown -7%, 12% of months); long/short top 3 vs bottom 3 on the F2 average model 0.36 (turnover 2.3 a month); most other variants are near zero or negative. These are the best of about 20 variants each, so selection inflates them.
- **Reading.** Monthly returns of the steel producers are close to unpredictable with free data beyond the one-month Chinese HRC lead, which works as a market-timing signal (raw returns, long/flat), not as a cross-sectional one. Adding more features and flexible models makes forecasts worse, not better (LightGBM worst), as expected with about 1,400 producer-months.
- **Holdout plan.** `final_models`: F3 avg and F2 avg on the primary target, chosen by a rule stated before the holdout (average models only; best R-squared and long/flat, best long/short), plus the baselines and the HRC benchmark. Holdout 2025-01 to 2026-10 (22 months): it can show whether signs hold or fail clearly; a Sharpe ratio over 22 months has a standard error of about 0.75, so it cannot prove an edge.

## Stage 3 holdout (run once, 2026-12-03; forecasts 2025-01 to 2026-10, 22 months, 220 producer-months)

- **Both chosen models failed.** Primary target (excess return, 1 month): F3 average R-squared against zero -3.7%, F2 average -4.4% (zero 0.0%, historical mean -2.2%, HRC benchmark -0.6%); their rank correlations across producers turned negative (-0.10 and -0.13); Clark-West p 0.93 and 0.94. Long/short top 3 vs bottom 3 at 10 bps: Sharpe -0.98 (F3) and -1.27 (F2), drawdowns -87% and -88% (sums of monthly returns). Long/flat: -0.26 and -0.44.
- **The HRC lead held its sign.** On raw returns (the Stage 2b form, a fixed rule, evaluated after the run as the pre-registered benchmark; same expanding OLS as the script, which it reproduces to 1e-7 on the excess target): R-squared +2.2% against zero, Clark-West t 1.54 (p 0.06); a one-standard-deviation HRC month goes with +1.9% the next month (Stage 2b: +2.5%). Its long/flat rule at 10 bps: Sharpe 0.46, drawdown -5%, in the market 12% of months, against equal-weight buy and hold Sharpe 0.84 (+28% a year, drawdown -21%) in a rising market.
- **Conclusion of Stage 3.** With free data, monthly returns of the ten steel producers are not predictable beyond the one-month Chinese HRC lead. The development period's portfolio results for the flexible models were selection noise, as the holdout shows. The HRC lead is a market-timing signal that lowers risk (it stays out of most months) rather than one that beat a strong buy-and-hold period. The holdout is now used; any later model needs new data to be tested on (for example months after 2026-10, or point-in-time consensus revisions once snapshots accumulate).

## Before modelling

Decide these first. Each one changes the model:

1. **Target.** The next-period return, for example the next 5 trading days, for each producer. Choose the horizon and whether it is raw or relative to the sector.
2. **Price field.** `price_field` is `adj_close` (`configs/features.yaml`). Confirm this is what you want for the target, because the cross-check uses unadjusted closes.
3. **Publication lags.** The panel uses 55 days for the three World Bank series and 45 for the PPI (`configs/panel.yaml`). `build_features.py` still uses 45 for all. Confirm on ALFRED when convenient.
4. **Split.** Use a time-ordered split with walk-forward evaluation. Do not shuffle rows, and do not let a model see values from after its feature date.
5. **Baseline.** Compare any model against a naive baseline, such as the previous return or zero return, before judging it.
6. **Coverage.** Check `data/MANIFEST.md` for the date range of each series. The monthly series start later than the prices, and the first rows are dropped.

## Known gaps and risks

- Fundamentals panel: values are as first reported, so a later correction of a tagging error (for example a CLF quarterly capex figure in 2019) affects only the dates after the correction was filed, and a single quarter derived from a wrongly tagged year-to-date figure can be off; annual sums of single periods match the reported years within 1% except three restated years (CLF revenue 2010 and 2018, Nucor net income 2016). Market cap jumps when a report shows new shares (CLF 2016, 2017, 2020, 2021 issuance), not on the issue date.
- Fundamentals: Japanese IFRS debt (bonds, borrowings and lease liabilities, from company extension elements) includes leases, while the US debt lines (current and non-current long-term debt) do not, so net debt and EV are not fully comparable across regions. Japanese share counts for 2017-2018 are estimated (net income over basic EPS).
- Fundamentals: ArcelorMittal's structured data come with its annual 20-F and its half-year 6-K (from 2018); its first- and third-quarter releases have none, so MT is half-yearly. Nucor reports no operating income line, so it is derived as pre-tax income plus interest expense; MT's buybacks use treasury share purchases. Japan stopped quarterly reports from April 2024: the EDINET API serves only about the last ten years of filings (older dates answer 404), so Nippon Steel and JFE start with filings from December 2016 (a 2015-2016 history would need another source); they are quarterly to the October-December 2023 quarter and half-yearly after (the first and third quarters now appear only in exchange earnings releases, which are not fetched). POSCO and Hyundai Steel wait for an OpenDART key; thyssenkrupp and Salzgitter have annual ESEF reports only.

- Analyst consensus (Yahoo quoteSummary) is unofficial and needs a session crumb; it may stop working, and Yahoo may ask EU connections for consent, which the script does not give. A failure never stops the refresh. History starts with the first run; coverage of the Asian producers is thin. The ICE BofA high-yield spread on FRED starts 2023-12-04 (FRED keeps about three years of ICE data); `us_baa_10y` is the long-history alternative. Alpha Vantage's EARNINGS_ESTIMATES may be premium-only; if so its requests fail and only the OVERVIEW analyst fields are saved.
- Coking coal and freight use stand-ins, not benchmarks. Dalian coking coal (Sina, unofficial endpoint, CNY, Chinese domestic market) is a real price; Warrior Met Coal (HCC) and BDRY are traded securities, so part of their link to steel shares is general market mood. A Platts, Argus or SGX coking coal series, or the Baltic indices, would need a paid source.
- Dalian coking coal rolls are found by size (more than 6 robust standard deviations), not by date. Check the list in `panel_quality.md` against the open-interest change after each change of rule.
- Scrap: no free daily scrap price with history. The real price used is the monthly US scrap PPI; the daily stand-in is Sims Ltd's share price (equity-mood caveat, as for HCC). Yahoo serves only the latest day of the CME HMS Turkey futures, so that series is accumulating from 2026-11 and is not in the panel. A daily US scrap price (AMM, Fastmarkets, Argus) needs a paid source.
- `fetch_prices.py` dates Yahoo bars by UTC date, which would be a day early for Sydney in Australian summer; `fetch_inputs.py` uses exchange-time dating (`yahoo_adj_local`) for Sims.
- Steel products: the Chinese SHFE HRC and rebar futures (Sina, unofficial endpoint, CNY, Chinese domestic market) and CME US HRC are the only product prices. European and Asian HRC, billets and slabs have no free source; `fetch_products.py` is a placeholder.
- Spreads are rules of thumb (1.6 t iron ore, 0.5 t coke per tonne of steel; no labour, energy or alloys) built from main or front-month contracts without roll adjustment, so a spread level can step when a leg switches contract. Read them as gross margin indices, not profit per tonne. The US spread has no coking coal leg (no US price).
- Fed G.17 series on FRED are revised after release, so the early months of `us_steel_capu` and `us_steel_ip` carry some look-ahead. ALFRED vintages would fix this.
- Japan and Korea power prices (JEPX, KPX) have no free API. The Japan LNG import price stands in for both.
- Yahoo Finance has no official API and is unofficial. It can rate-limit or change. Failed series are logged, the rest still run, transient errors are retried, and a run with more than 30% failures exits with code 3.
- The Alpha Vantage cross-check covers only NUE, STLD, CLF and MT, and only the last 100 trading days. The free tier allows 25 requests a day and 5 a minute. Add other tickers after verifying their symbols.
- The model will use adj_close from Yahoo (`price_field` in `configs/features.yaml`). The cross-check does not change this.
- The 45-day monthly publication lag is not right for the energy and iron-ore series, as above.
- FRED's CSV endpoint stalled on custom User-Agent strings during testing. The fix sends no User-Agent to FRED. If FRED starts stalling again, check this first.
- Yahoo FX dating: the value dated D is the rate at the start of D (end of the previous trading day). Measured on 2015-2026: H.10 on d matches Yahoo on the next date (daily-change correlation 0.65-0.79, against about 0.2 on the same date). Raw dates are kept; `compare_fx.py` and feature building align them. H.10 is the primary FX series.
- Dating checked 2026-12-02 with lagged correlations of daily changes: Yahoo futures (HRC, iron ore, Henry Hub vs FRED spot) and the indices line up best on the same date, so the UTC dating in `fetch_prices.py` is fine for them.
- HRC futures are a monthly-average contract: 82% of squared daily moves are roll jumps (removed in the panel), and 34% of days are unchanged. Use weekly data for HRC, or find a second-month or spot HRC series.
- Iron ore futures also roll at month start (99 jumps removed; 61% of squared daily moves).
- `build_features.py` (the first, wide feature table) takes logs of the power series, which are sometimes negative, so it prints a RuntimeWarning and leaves those changes empty. The Stage 0 panel uses simple differences for power instead.
- `fetch_entsoe` groups power by UTC date, not Central European date. Each daily mean therefore includes one or two hours of the next delivery day.
- `fetch_entsoe` in `fetch_inputs.py` imports `datetime` locally as `_dt`. It works, but it can be simplified.

## How to change things

| Change | Where to edit |
| --- | --- |
| Add or remove a producer | `EQUITIES` in `fetch_prices.py`, and `universe` in `configs/features.yaml` |
| Add or change an input series | `SERIES` in `fetch_inputs.py`. Also add it to `monthly_series` or `daily_series` in `configs/features.yaml` |
| Change fill or publication-lag rules | `configs/features.yaml`, plus the README's missing-value section in the same PR |
| Add a product source | A fetch function in `fetch_products.py` that returns `(date, series, value)` rows, then `append_rows` from `common.py` |
| Add a cross-check ticker | `AV_SYMBOLS` in `fetch_crosscheck_alphavantage.py`, after verifying the symbol |
| Accept a known bad price row | `configs/validation.yaml`: ticker, date, exact close and a reason. Never edit the raw file |
| Change the cross-check tolerance | `--tolerance` in `compare_sources.py` (default 0.5%) |
| Change the start date | The `--start` option of the fetch scripts |
| Change the schedule or refresh steps | The scheduled task, and `scripts/refresh_daily.sh` in a PR |
| Change the branch gate | The ruleset "Protect main" in GitHub settings, and `.github/workflows/validate.yml` in a PR |
