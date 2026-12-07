# Steel share price data pipeline: handoff and reference

> **Closed study (2026-12-07).** `data/raw/` is frozen as of 2026-12-05: it is the evidence behind Stages 0-3 and Track A. The daily refresh and its timer are retired; the live versions of these datasets, their fetchers and a nightly refresh (GitHub Actions) are in the shared repository `market-data`. The fetchers under `scripts/fetch/` are kept as a record of how the data was collected; do not run them here. No forward ledger (decision 2026-12-07).

As of 2026-12-04.

The pipeline fetches free market data for ten steel producers and their inputs, stores it append-only in the GitHub repo, and refreshes it on weekdays through a pull request. Stages 0-3 are finished: monthly and weekly returns are close to unpredictable with free data, and only the one-month Chinese HRC lead held out of sample. The new program (Track A here, Tracks B and C in `metals-equity-research`) is described in `docs/STATUS.md`.

This file is the reference: where things are, sources, data rules, known gaps, how to change things and the change log. Current state: `docs/STATUS.md`. Decisions: `docs/DECISIONS.md`. Findings of each stage: `docs/findings/`. How to run each stage: `README.md`.

## Dashboard

- "Steel producers vs inputs: Stage 1 correlations and Stage 2 regressions" on claude.ai: https://claude.ai/artifact/8bYugeKiqZpPjUfY7ScC3T
- It shows saved result files, not live data. To refresh it after a rerun, run the export scripts (`export_stage1_dashboard.py`, `export_stage2_dashboard.py`, `export_stage2b_dashboard.py`, `export_fundamentals_dashboard.py`) and ask Claude to upload the new JSON files from `data/processed/stage1/dashboard/`, `data/processed/stage2/dashboard/`, `data/processed/stage2b/dashboard/` and `data/processed/fundamentals/dashboard/`.
- Sections: Stage 1 correlations, Stage 2 regressions, Stage 2b Chinese steel prices (weekly model, Granger, monthly predictors, the Chinese HRC lead and a timing rule), Fundamentals (latest valuation, profitability and balance-sheet ratios for the six covered producers, and their month-end history as known at the time). The Stage 2b and Fundamentals sections' scripts are separate files of the dashboard (`s2b.js`, `fund.js`).

## Working with Claude

- From 2026-12-04 the main workspace is Claude Code on the laptop, started in this folder (`claude`). It reads `CLAUDE.md` (rules, layout, commands; it imports `docs/STATUS.md` and `docs/RESEARCH_PROTOCOL.md`) and `.claude/` (permissions, hooks, path-scoped rules, skills). It runs commands itself; the user approves them through the permission prompts.
- Skills: `/new-stage` (design, then the decisions that matter, then code), `/prereg` (pre-registration before results), `/ship-pr` (branch, commit, push, `sleep 30`, checks, merge; only the user starts it).
- Hooks: edits to `.env`, `.git/` and `data/raw/` through Claude's file tools are blocked; each session starts with the git status and the next refresh time.
- Uncommitted changes stop the 23:37 refresh (`refresh_daily.sh` needs a clean working tree). Commit through a branch and pull request; `main` is protected. Wait 30 seconds before `gh pr checks --watch`, or the merge step can be skipped because no check has started yet.
- Claude in the claude.ai chat app can still read and write this folder through the desktop app's folder bridge, but it cannot run commands here.

## Repo and location

- GitHub: `dmytrolyppa-cpu/steel-share-price` (public)
- Local folder: `/home/dmytro/steel-share-price`
- Python environment: `.venv`, activated with `source .venv/bin/activate`. Dependencies: `requirements.txt` (pandas, numpy, pyyaml; the pipeline and CI), `requirements-analysis.txt` (analysis scripts), `requirements-dev.txt` (pytest, ruff, pre-commit; CI's `tests` job). Tool settings in `pyproject.toml`.
- Secrets go in `.env` in the repo root (git-ignored, loaded by `common.py`):
  - `ENTSOE_TOKEN`: the two EU power series (set on the laptop)
  - `ALPHAVANTAGE_API_KEY`: the cross-check (set on the laptop)
  - `EDINET_API_KEY`: Japanese financial statements (set on the laptop, 2026-12-03)
  - `SEC_USER_AGENT`: name and contact email the SEC requires from automated clients (no key)
  - `OPENDART_API_KEY`: Korean financial statements (not yet)
  - The FRED series do not need a key. They use FRED's public CSV endpoint.
- Shell environment variables take priority over the file.
- `gh` (GitHub CLI) is installed and logged in on the laptop with the `repo` and `workflow` scopes. The refresh script needs it.
- Sister repo for Tracks B and C: `dmytrolyppa-cpu/metals-equity-research` (public; to be created).

## Files

| File | Purpose |
| --- | --- |
| `scripts/refresh_daily.sh` | Daily refresh: creates a `refresh/<date>` branch, fetches (consensus snapshots report only), validates, builds the panel (report only), runs the cross-check (report only), opens a PR, waits 30 seconds, and merges only if `check_data` passes |
| `scripts/systemd/` | `steel-refresh.service` and `steel-refresh.timer` (weekdays 23:37, catch-up after sleep) and the install notes |
| `CLAUDE.md`, `.claude/` | Instructions, permissions, hooks, path-scoped rules and skills for Claude Code |
| `docs/STATUS.md`, `docs/DECISIONS.md`, `docs/RESEARCH_PROTOCOL.md` | Current state, dated decision log, research rules |
| `docs/findings/` | Findings of each finished stage (moved from this file on 2026-12-04) |
| `prereg/` | Pre-registrations, committed before results are seen; `TEMPLATE.md` |
| `lib/` | Shared helpers for new code: `stats.py` (BH, Newey-West, Diebold-Mariano, Clark-West, out-of-sample R², QLIKE), `data.py` (latest version per key), `trials.py` (trial log) |
| `tests/` | pytest tests for `lib/` and the repo rules |
| `experiments/trials.csv` | Trial log: one row per analysis run (committed) |
| `.github/workflows/validate.yml` | GitHub checks on every PR to `main`: `check_data` (runs `check_data.py`; required by the ruleset) and `tests` (pytest and ruff on `lib/` and `tests/`) |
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
| `scripts/fetch/fetch_products.py` | Placeholder. No free product source is configured; not in the refresh since 2026-12-04 |
| `scripts/fetch/fetch_crosscheck_alphavantage.py` | Alpha Vantage last 100 trading days, unadjusted closes, for 4 verified tickers. Report only in the pipeline |
| `scripts/validate/check_data.py` | Checks duplicates, bad values, price consistency, stale series, gaps and the cross-check file. Exits 1 on errors |
| `scripts/validate/compare_sources.py` | Compares Yahoo and Alpha Vantage closes and writes `data/processed/crosscheck_report.csv`. Report only |
| `data/raw/prices/crosscheck_alphavantage_daily.csv` | Append-only cross-check closes. No adj_close |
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
| `.gitignore` | Excludes `.venv`, `.env`, `data/processed/`, `data/cache/`, `CLAUDE.local.md` and `.claude/settings.local.json` |

## Data rules

- Raw files are append-only. A row is added only when its key is new or its values changed.
- Every appended row carries `retrieved_at`. When a dividend restates adj_close, the changed rows are appended as new versions. Readers take the latest version per key.
- Raw files are never filled or edited by hand. Gaps stay as they are.
- Gap handling and alignment are in `build_panel.py` (settings in `configs/panel.yaml`; README, "Return panel"): producer returns are never forward-filled; daily inputs are aligned as of each producer's close with a maximum age; monthly series count as known after a per-series publication lag; targets are never filled. `build_features.py`, the first wide feature table, was removed on 2026-12-04 (no script read its output).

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

The panel (`configs/panel.yaml`, `monthly_series`) uses per-series lags: 45 days for the PPIs, 55 for the three World Bank series, 50 for G.17. Checking earlier months on ALFRED would confirm them.

## Daily refresh (systemd timer)

- Units: `scripts/systemd/steel-refresh.service` and `steel-refresh.timer`, installed in `~/.config/systemd/user/` (install, check and pause commands in `scripts/systemd/README.md`).
- Schedule: Monday to Friday at 23:37, laptop time (Europe/Madrid). `Persistent=true` runs a missed refresh once the laptop wakes. No Claude app is needed.
- Steps: `bash scripts/refresh_daily.sh` in the repo. Output: `journalctl --user -u steel-refresh.service --since today`. Look for `Merged refresh for <date>`, `No new data`, a `STOP:` line or `PR left open`.
- After a stop: read the STOP line and the FAIL or ERROR lines. Never force a push, never edit raw files.
- Until 2026-12-04 a scheduled Claude task ran the script ("Steel data daily refresh", `trig_015en94LKwSetdY8osD1PpHg`); it is retired once the timer has run successfully.

## Git and branch protection

- Work on `main` happens through pull requests. Direct pushes are rejected by the ruleset.
- The PR check is `check_data`, from `.github/workflows/validate.yml`.
- Force pushes and branch deletions are blocked on `main`.
- Refresh branches are named `refresh/<date>` and are deleted after merge.
- The token used for git pushes needs the `workflow` scope to change `.github/workflows/`.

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
- Models use adj_close from Yahoo (`price_field` in `configs/panel.yaml`). The cross-check does not change this.
- FRED's CSV endpoint stalled on custom User-Agent strings during testing. The fix sends no User-Agent to FRED. If FRED starts stalling again, check this first.
- Yahoo FX dating: the value dated D is the rate at the start of D (end of the previous trading day). Measured on 2015-2026: H.10 on d matches Yahoo on the next date (daily-change correlation 0.65-0.79, against about 0.2 on the same date). Raw dates are kept; `compare_fx.py` and feature building align them. H.10 is the primary FX series.
- Dating checked 2026-12-02 with lagged correlations of daily changes: Yahoo futures (HRC, iron ore, Henry Hub vs FRED spot) and the indices line up best on the same date, so the UTC dating in `fetch_prices.py` is fine for them.
- HRC futures are a monthly-average contract: 82% of squared daily moves are roll jumps (removed in the panel), and 34% of days are unchanged. Use weekly data for HRC, or find a second-month or spot HRC series.
- Iron ore futures also roll at month start (99 jumps removed; 61% of squared daily moves).
- `fetch_entsoe` groups power by UTC date, not Central European date. Each daily mean therefore includes one or two hours of the next delivery day.
- `fetch_entsoe` in `fetch_inputs.py` imports `datetime` locally as `_dt`. It works, but it can be simplified.

## How to change things

| Change | Where to edit |
| --- | --- |
| Add or remove a producer | `EQUITIES` in `fetch_prices.py`, and `producers` in `configs/panel.yaml` |
| Add or change an input series | `SERIES` in `fetch_inputs.py`. Also add it to `daily_series` or `monthly_series` in `configs/panel.yaml` |
| Change alignment, maximum-age or publication-lag rules | `configs/panel.yaml`, plus the README's "Return panel" section in the same PR |
| Add a product source | A fetch function in `fetch_products.py` that returns `(date, series, value)` rows, then `append_rows` from `common.py` |
| Add a cross-check ticker | `AV_SYMBOLS` in `fetch_crosscheck_alphavantage.py`, after verifying the symbol |
| Accept a known bad price row | `configs/validation.yaml`: ticker, date, exact close and a reason. Never edit the raw file |
| Change the cross-check tolerance | `--tolerance` in `compare_sources.py` (default 0.5%) |
| Change the start date | The `--start` option of the fetch scripts |
| Change the schedule or refresh steps | `scripts/systemd/steel-refresh.timer` (copy it to `~/.config/systemd/user/` and `systemctl --user daemon-reload`) and `scripts/refresh_daily.sh`, in a PR |
| Record a decision | `docs/DECISIONS.md` (dated), and `docs/STATUS.md` if the next step changes |
| Change the branch gate | The ruleset "Protect main" in GitHub settings, and `.github/workflows/validate.yml` in a PR (the `tests` job can be added to the required checks there) |

## Change log

| Date | Change |
| --- | --- |
| 2026-12-04 | Housekeeping for the new program: `CLAUDE.md` and `.claude/` (permissions, hooks, rules, skills) for Claude Code; findings moved to `docs/findings/`, plus `docs/STATUS.md`, `DECISIONS.md`, `RESEARCH_PROTOCOL.md` and `prereg/`; `lib/` (shared statistics, trial log) with pytest tests, `pyproject.toml`, `requirements-dev.txt`, pre-commit config and a `tests` CI job; refresh: `build_features.py` and `configs/features.yaml` removed, `fetch_products.py` out of the refresh, `sleep 30` before the check watch, plain commit message; systemd user timer replaces the scheduled Claude task |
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
