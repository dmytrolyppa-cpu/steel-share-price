#!/usr/bin/env bash
# SessionStart hook: plain text printed here is added to Claude's context.
# Shows the branch, uncommitted files and the next refresh, so a session never
# forgets that the 23:37 refresh needs a clean working tree.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "?")
changes=$(git status --porcelain 2>/dev/null)
echo "Repo status at session start: branch ${branch}."
if [[ -n "$changes" ]]; then
  echo "Uncommitted changes ($(echo "$changes" | wc -l) files). Commit them through a branch and PR before 23:37:"
  echo "$changes" | head -15
else
  echo "Working tree clean."
fi

next=$(systemctl --user list-timers steel-refresh.timer --no-legend 2>/dev/null | awk '{print $1, $2, $3}')
if [[ -n "$next" ]]; then
  echo "Next data refresh (systemd timer): ${next}."
else
  echo "The systemd refresh timer is not installed (see scripts/systemd/README.md)."
fi
exit 0
