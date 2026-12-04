---
paths:
  - "scripts/analysis/**"
  - "scripts/features/**"
  - "lib/**"
  - "prereg/**"
---

# Analysis code

- Check `prereg/` first: if the analysis has a pre-registration, follow its primary specification exactly; anything else is labelled exploratory.
- Features use only data known at the feature date: `<series>__ret_known` and `__lvl_known` columns, publication lags from `configs/panel.yaml`, fundamentals from the trading day after filing. Never use the overlap columns (`__ret`, `__lvl`) as predictors.
- Walk forward: expanding or rolling windows, refit in time order, gap equal to the forecast horizon, scaling and tuning on the training window only. Assert it in the code, as `stage3_models.py` does.
- Compare against strong baselines (returns: zero, historical mean, SHFE HRC 1-month lead; volatility: HAR-RV, EWMA, GJR-GARCH).
- Use `lib.stats` (bh, nw_t, dm_test, clark_west, oos_r2, qlike, mse_log) instead of new copies; add a test in `tests/` for any new helper.
- Call `lib.trials.log_trial` once per run with the number of variants compared.
- A test period marked "run once" is computed only behind an explicit flag (like `--holdout`), never by default.
- Settings go in `configs/<stage>.yaml`, not in the script. Outputs go to `data/processed/<stage>/` with a `summary.md` and an `errors.txt`; one failing analysis must not stop the others.
- Do not edit the frozen stage scripts (`stage1_correlations.py`, `stage2_econometrics.py`, `stage2b_*.py`, `stage3_models.py`, `margins_earnings.py`, `consensus_tests.py`).
