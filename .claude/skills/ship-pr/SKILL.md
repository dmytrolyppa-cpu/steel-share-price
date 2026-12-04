---
name: ship-pr
description: Commit the current work on a branch, open a pull request to the protected main branch, wait for the checks and merge when they pass.
disable-model-invocation: true
---

Ship the current changes through a pull request. $ARGUMENTS is an optional short description of the change.

1. Run `git status` and `git diff --stat`. List what will be committed. Stop and ask if anything looks unintended: files in `data/raw/` changed by hand, `.env`, large files, generated outputs from `data/processed/`.
2. Run `pytest -q` and `ruff check lib tests`. If either fails, stop and report.
3. If on `main`, create a branch: `git checkout -b <type>/<short-name>` (types: `feat`, `fix`, `docs`, `data`, `chore`, `analysis`).
4. Stage the intended files by name (not `git add -A` when untracked files are present that the user did not mention), then commit with a short imperative subject and a body that says what changed and why.
5. `git push -u origin <branch>`.
6. `gh pr create --base main --title "<subject>" --body "<what changed, why, how it was checked>"`.
7. `sleep 30`, then `gh pr checks --watch --fail-fast`.
8. If the checks pass: `gh pr merge --squash --delete-branch`, then `git checkout main && git pull --ff-only`. If they fail: show the failing check's log (`gh run view --log-failed`), leave the PR open and report.
9. Finish with `git status`: the working tree must be clean (the 23:37 refresh stops otherwise).
