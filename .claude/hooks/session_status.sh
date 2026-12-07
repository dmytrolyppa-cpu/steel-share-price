#!/usr/bin/env bash
# SessionStart hook: plain text printed here is added to Claude's context.
# Shows the branch and uncommitted files, so a session never ends with a dirty tree.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "?")
changes=$(git status --porcelain 2>/dev/null)
echo "Repo status at session start: branch ${branch}."
if [[ -n "$changes" ]]; then
  echo "Uncommitted changes ($(echo "$changes" | wc -l) files). Commit them through a branch and PR:"
  echo "$changes" | head -15
else
  echo "Working tree clean."
fi
echo "Closed study: data/raw is frozen (2026-12-05); live data comes from ~/market-data (mdata)."
exit 0
