---
name: prereg
description: Write and commit a pre-registration for a test before its results are seen. Use before running any new test, model or holdout.
---

Write the pre-registration for: $ARGUMENTS

1. Copy `prereg/TEMPLATE.md` to `prereg/<track-or-stage>.md` and fill every section from the agreed design and `docs/DECISIONS.md`. Use numbers, not intentions: the exact target, the fixed feature list, the test period dates, the metric, the decision thresholds.
2. Fill "Power" with a calculation, not a guess (T = 4 / R² independent periods for t about 2; correlated stocks count as fewer series).
3. Name at least one placebo test that would expose a false result.
4. Show the file to the user and ask for changes. When they agree, commit it on its own (`prereg: <name>`) and ship it with `/ship-pr` before writing any code that produces results.
5. Later changes go in the "Amendments" section with a date and a reason; never edit the original sections after the commit.
