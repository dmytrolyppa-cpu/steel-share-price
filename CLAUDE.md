# steel-share-price: instructions for Claude

Research on whether free data can forecast the shares of ten steel producers (NUE, STLD, CLF, MT, thyssenkrupp, Salzgitter, Nippon Steel, JFE, POSCO, Hyundai Steel), 2015 onward. An append-only data pipeline refreshes daily. Stages 0-3 and Track A (risk forecasting) are finished (`docs/findings/`). This repo now keeps the steel study and its forward ledger; the second program (a portfolio of strategies on free data) lives in a new repo (see `docs/STATUS.md`).

@docs/STATUS.md
@docs/RESEARCH_PROTOCOL.md

## How we work
- The user decides; Claude proposes. Before code for a new stage, propose a design and ask only the decisions that matter (`/new-stage`). Record each decision in `docs/DECISIONS.md` (dated).
- Commit a pre-registration before looking at results (`/prereg`).
- Claude runs commands itself; the user approves them through the permission prompts. Say in one line what a command changes when it touches git, data or the system.
- Read outputs from `data/processed/` and check them before interpreting: row counts, date ranges, missing values, and whether known results (for example the HRC lead's sign) still reproduce.
- Write docs and summaries in plain English: short sentences, numbers with units, terms defined once.

## Hard rules
1. **Keys** live in `.env` (git-ignored). Never read, print, log or paste keys or URLs that contain keys. Scripts load keys through `scripts/fetch/common.py`.
2. **Raw data is append-only.** Only fetch scripts write `data/raw/` (`append_rows` in `common.py`). Never edit, reorder, fill or delete raw rows. A row wrong at the source goes into `configs/validation.yaml` with a reason.
3. **`main` is protected.** Every change goes on a branch with a pull request (`/ship-pr`). Wait 30 seconds (`sleep 30`) before `gh pr checks --watch`. Never force-push.
4. **Never end a session with uncommitted changes.** The 23:37 refresh (systemd timer) stops on a dirty working tree.
5. **Point in time.** A feature dated t uses only data known at t (`__ret_known` columns, publication lags in `configs/panel.yaml`, filing dates, acceptance times). Walk forward only; never shuffle time.
6. **Holdouts are run once.** Used: Stage 3 returns 2025-01 to 2026-10; Track A volatility 2024-01 to 2026-10 (run 2026-12-04). New effects are tested on forward months (ledger).
7. **Finished stages are frozen.** Do not refactor `scripts/analysis/stage*.py`, `margins_earnings.py` or `consensus_tests.py`. New shared code goes in `lib/` with tests.
8. **Log every analysis run** with `lib.trials.log_trial` (appends to `experiments/trials.csv`).

## Layout
- `data/raw/` append-only sources (prices, inputs, factors, fundamentals, consensus); `data/processed/` rebuilt, git-ignored; `data/MANIFEST.md` generated
- `scripts/fetch/` one fetcher per source; `scripts/validate/` checks; `scripts/features/` panels (`build_panel.py`, `build_monthly_features.py`, `build_fundamentals.py`); `scripts/analysis/` one script per stage; `scripts/systemd/` refresh timer
- `configs/` settings per script (`panel.yaml` is the main one for alignment and lags)
- `lib/` shared helpers (`stats.py`, `data.py`, `trials.py`); `tests/` pytest
- `docs/` status, decisions, protocol, findings; `prereg/` pre-registrations; `experiments/trials.csv` trial log
- `HANDOFF.md` reference: files table, sources, data rules, known gaps, how to change things, change log. `README.md`: how to run each stage.

## Commands
```bash
source .venv/bin/activate
pytest -q && ruff check lib tests                 # tests and lint (CI job "tests")
python3 scripts/validate/check_data.py            # data checks (CI job "check_data")
python3 scripts/features/build_panel.py           # rebuild the daily and weekly panels
bash scripts/refresh_daily.sh                     # the daily refresh (normally the timer runs it)
journalctl --user -u steel-refresh.service --since today   # last refresh output
```
Analysis packages: `requirements-analysis.txt` (statsmodels, linearmodels, scikit-learn, lightgbm); Track A adds `arch`.

## Environment notes
- Laptop: Linux, Python virtual environment in `.venv`; CI uses Python 3.12, the same as the laptop (scipy 1.18 needs 3.12).
- The GitHub CLI `gh` is logged in with the `repo` and `workflow` scopes; the refresh needs it.
- Yahoo, Sina and Alpha Vantage are unofficial or rate-limited: Alpha Vantage's free key allows 25 requests a day (consensus uses 4, the price cross-check 4).
