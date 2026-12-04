# Research protocol

Rules for every new test, learned from Stages 0-3. If a rule cannot be followed, say so in the pre-registration and explain why.

1. **Decision first.** Name the decision the forecast will drive (sector timing, position size, which stocks), then choose the target and metric to fit it. A sector decision needs one forecast for the basket, not ten stock forecasts.
2. **Power before data.** Before fetching or modelling, estimate the smallest effect the test can detect (t about 2 needs roughly T = 4 / R² independent periods: 400 months for a monthly R² of 1%). Count effective observations: correlated stocks are not independent. If a realistic effect is undetectable, change the design.
3. **Pre-register.** Write `prereg/<track>.md` from `prereg/TEMPLATE.md` and commit it before looking at the results: hypothesis, data, primary specification, metric, baselines, decision rule, placebo tests. The commit time proves the order. Later changes go in a dated "Amendments" section, never silently.
4. **Strong baselines.** Returns: zero, historical mean, the HRC lead. Volatility: HAR-RV, EWMA, GJR-GARCH (not "zero" or a constant). A model must beat these out of sample.
5. **Point in time.** A feature dated t uses only data known at t: `__ret_known` columns, publication lags from `configs/panel.yaml`, filing dates for fundamentals, acceptance times for text. Write a test that recomputes features from data cut at the as-of date and checks they match the stored values.
6. **Walk forward only.** Expanding or rolling windows, refits in time order, a gap equal to the horizon, hyperparameters chosen inside the training window. Never shuffle rows.
7. **Holdout once.** The test period is run once with the models chosen by a rule stated beforehand; the result is recorded whatever it is. Used holdouts: Stage 3 returns 2025-01 to 2026-10; Track A volatility 2024-01 to 2026-10 (run 2026-12-04).
8. **Count every trial.** Each analysis run appends a row to `experiments/trials.csv` (`lib.trials.log_trial`), with the number of variants it compared. Benjamini-Hochberg within each family of tests; for a best-of-N strategy report the deflated Sharpe ratio or Hansen's SPA test (`arch`).
9. **Try to falsify.** Include placebo tests: features shuffled across months must not help; stocks mapped to the wrong commodity must not show the effect; the signal moved one period later should weaken.
10. **Economic value, honestly.** Costs at 0, 10 and 25 bps per side, turnover, maximum drawdown, exposure; no leverage unless stated. A Sharpe ratio over T years has a standard error of about sqrt(1/T): 22 months cannot prove an edge.
11. **Forward ledger.** Frozen models write their forecasts before each period starts and commit them. These new months are the only clean test left for effects found on past data.
12. **Report.** What was tested, how many variants, what failed, effect sizes with intervals. Findings go to `docs/findings/`, decisions to `docs/DECISIONS.md`.
