# Steel share price data pipeline: handoff summary

As of 2026-11-30.

The pipeline fetches free market data for ten steel producers and their inputs, stores it append-only in the GitHub repo, and refreshes it on weekdays.

## Repo and location

- GitHub: `dmytrolyppa-cpu/steel-share-price`
- Local folder: `/home/dmytro/steel-share-price`
- Python environment: `.venv`, activated with `source .venv/bin/activate`. Dependencies are in `requirements.txt`: pandas, numpy, pyyaml.
- Secrets go in `.env` in the repo root (git-ignored, loaded by `common.py`): `ENTSOE_TOKEN`, needed only for the two EU power series; `ALPHAVANTAGE_API_KEY`, needed only for the cross-check. Shell environment variables take priority over the file.

## Files

| File | Purpose |
| --- | --- |
| `scripts/fetch/common.py` | Shared helpers: append-only writes with `retrieved_at`, retries with backoff for HTTP 429, 5xx and network errors, the 30% failure threshold, and the manifest writer |
| `scripts/fetch/fetch_prices.py` | Yahoo Finance daily OHLC, adj_close and volume for 10 producers. Exit 2 if some fail, 3 if more than 30% fail |
| `scripts/fetch/fetch_inputs.py` | FRED, Yahoo futures and ENTSO-E day-ahead power series. Same exit codes |
| `scripts/fetch/fetch_products.py` | Placeholder. No free product source is configured |
| `scripts/fetch/fetch_crosscheck_alphavantage.py` | Alpha Vantage last 100 trading days, unadjusted closes, for 4 verified tickers. Report-only in the pipeline |
| `scripts/validate/check_data.py` | Checks duplicates, bad values, price consistency, stale series and gaps, and the cross-check file. Exits 1 on errors |
| `scripts/validate/compare_sources.py` | Compares Yahoo and Alpha Vantage closes and writes `data/processed/crosscheck_report.csv`. Report only |
| `data/raw/prices/crosscheck_alphavantage_daily.csv` | Append-only cross-check closes. No adj_close |
| `scripts/features/build_features.py` | Builds `data/processed/features.csv` from the latest version of each row |
| `configs/features.yaml` | Universe, lookbacks, fill limit and publication lag |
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
  2. Monthly inputs: shifted by a 45-day publication lag, then forward-filled.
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
| Steel products (HRC, rebar, billets, slabs, pig iron) | None yet | n/a | n/a |

Coking coal and scrap are not configured yet.

## Scheduled task

- Name: Steel data daily refresh
- ID: `trig_015en94LKwSetdY8osD1PpHg`
- Schedule: Monday to Friday at 23:37, Europe/Madrid
- Runs on this computer. The Claude desktop app must be open and the computer awake.
- Approval mode: automatic. It commits and pushes changed raw data to `main` without asking.
- Steps: fetch prices, fetch inputs, fetch products, validate, build features, then commit and push. It doesn't commit or push when validation fails.
- The steps live in the task instructions, not in a file in the repo.
- Not yet in the task: the Alpha Vantage cross-check and `compare_sources.py`. Add them after `build_features`, before the commit, once `ALPHAVANTAGE_API_KEY` is set on this computer. Their failure must not stop the commit.

## Known gaps and risks

- Coking coal and scrap have no configured source. Add them to `fetch_inputs.py` once a source is chosen.
- Steel products have no free source. `fetch_products.py` is a placeholder.
- Japan and Korea power prices (JEPX, KPX) have no free API. The Japan LNG import price stands in for both.
- Yahoo Finance has no official API and is unofficial. It can rate-limit or change. Failed series are logged, the rest still run, transient errors are retried, and a run with more than 30% failures exits with code 3.
- The Alpha Vantage cross-check covers only NUE, STLD, CLF and MT, and only the last 100 trading days. The free tier allows 25 requests a day and 5 a minute. Add other tickers after verifying their symbols.
- The model still uses adj_close from Yahoo (`price_field` in `configs/features.yaml`). The cross-check does not change this.
- The 45-day monthly publication lag is a conservative guess. Check the actual release timing per series.
- `fetch_entsoe` in `fetch_inputs.py` imports `datetime` locally as `_dt`. It works, but it can be simplified.
- The automatic approval mode means a bad run can push to `main` without review.

## How to change things

| Change | Where to edit |
| --- | --- |
| Add or remove a producer | `EQUITIES` in `fetch_prices.py`, and `universe` in `configs/features.yaml` |
| Add or change an input series | `SERIES` in `fetch_inputs.py`. Also add it to `monthly_series` or `daily_series` in `configs/features.yaml` |
| Change fill or publication-lag rules | `configs/features.yaml`, plus the README's missing-value section in the same commit |
| Add a product source | A fetch function in `fetch_products.py` that returns `(date, series, value)` rows, then `append_rows` from `common.py` |
| Add a cross-check ticker | `AV_SYMBOLS` in `fetch_crosscheck_alphavantage.py`, after verifying the symbol |
| Accept a known bad price row | `configs/validation.yaml`: ticker, date, exact close and a reason. Never edit the raw file |
| Change the cross-check tolerance | `--tolerance` in `compare_sources.py` (default 0.5%) |
| Change the start date | The `--start` option of the fetch scripts |
| Change the schedule or steps | The scheduled task. Optionally, first add `scripts/refresh_daily.sh` to the repo |
