#!/usr/bin/env bash
# Daily refresh: fetch, validate, build, then open a PR with the new raw data.
# Merges the PR only if the GitHub check "check_data" passes.
# Usage: bash scripts/refresh_daily.sh
set -euo pipefail

REPO="/home/dmytro/steel-share-price"
cd "$REPO"
source .venv/bin/activate

if [[ -n "$(git status --porcelain)" ]]; then
  echo "STOP: working tree not clean; commit or stash first" >&2
  exit 1
fi

git checkout main
git pull --ff-only origin main
BRANCH="refresh/$(date +%F)"
git checkout -B "$BRANCH" main

# Stops the run. The branch is left as it is so you can inspect it.
fail() {
  echo "STOP: $1" >&2
  echo "Branch $BRANCH left in place. Discard with: git checkout main && git branch -D $BRANCH" >&2
  exit 1
}

# Exit 0 ok, 2 partial (continue), 3 too many failures (stop).
run_fetch() {
  local name="$1"; shift
  local rc=0
  set +e
  "$@"
  rc=$?
  set -e
  if [[ $rc -eq 3 ]]; then fail "$name: more than 30% failed"; fi
  if [[ $rc -eq 2 ]]; then echo "WARN: $name partial failure (exit 2), continuing"; fi
}

run_fetch fetch_prices  python3 scripts/fetch/fetch_prices.py
run_fetch fetch_inputs  python3 scripts/fetch/fetch_inputs.py
run_fetch fetch_products python3 scripts/fetch/fetch_products.py
run_fetch fetch_factors python3 scripts/fetch/fetch_factors.py

# Analyst consensus snapshots: report only. Yahoo's endpoint needs a session crumb and can
# refuse; a failure never stops the data refresh. Runs before check_data so its file is checked.
set +e
python3 scripts/fetch/fetch_consensus.py || echo "WARN: fetch_consensus failed (data refresh continues)"
set -e

python3 scripts/validate/check_data.py || fail "check_data failed (see ERROR lines above)"
python3 scripts/features/build_features.py || fail "build_features failed"

# Stage 0 panel: report only, rebuilds data/processed/ and never stops the run.
set +e
python3 scripts/features/build_panel.py || echo "WARN: build_panel failed (data refresh continues)"
set -e

# Cross-check is report only: it never stops the run.
set +e
python3 scripts/fetch/fetch_crosscheck_alphavantage.py
python3 scripts/validate/compare_sources.py
python3 scripts/validate/compare_fx.py
set -e

if git diff --quiet -- data/raw data/MANIFEST.md && \
   [[ -z "$(git ls-files --others --exclude-standard data/raw)" ]]; then
  echo "No new data. Nothing to commit."
  git checkout -q main
  git branch -D "$BRANCH"
  exit 0
fi

git add data/raw data/MANIFEST.md
git commit -m "Refresh data $(date +%F)" \
  -m "Co-Authored-By: Claude Haiku 5.5 <noreply@anthropic.com>" \
  -m "Claude-Session: https://claude.ai/code/session_01MErWUvFmm9u4haQaEQ4Qob"
git push -u origin "$BRANCH"

gh pr create --base main --head "$BRANCH" \
  --title "Refresh data $(date +%F)" \
  --body "Automated daily refresh. check_data passed locally. Cross-check report is informational."

# Merge only if GitHub reports the checks as passing. If none are reported, do not merge.
if gh pr checks "$BRANCH" --watch --fail-fast; then
  gh pr merge "$BRANCH" --squash --delete-branch
  git checkout -q main
  git pull --ff-only origin main
  echo "Merged refresh for $(date +%F)."
else
  echo "PR left open: checks failed or none reported. Review it on GitHub." >&2
  git checkout -q main
  exit 1
fi
