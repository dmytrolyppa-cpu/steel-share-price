"""Trial log: one row per analysis run, appended to experiments/trials.csv.

Counting every variant tried is what lets a "best of N" result be judged fairly
(Benjamini-Hochberg within a family, deflated Sharpe ratio, Hansen's SPA test).
The file is committed: it is a record of what was tried, like the raw data.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TRIALS = REPO / "experiments" / "trials.csv"
COLUMNS = [
    "run_at",
    "git_sha",
    "dirty",
    "track",
    "script",
    "run",
    "config_hash",
    "n_variants",
    "primary_metric",
    "primary_value",
    "notes",
]


def _git(*args):
    try:
        return subprocess.run(
            ["git", *args], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def config_hash(config) -> str:
    """Short, stable hash of a config (a dict, or the text of a YAML file)."""
    text = config if isinstance(config, str) else json.dumps(config, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def log_trial(
    track,
    script,
    run,
    config,
    n_variants,
    primary_metric,
    primary_value,
    notes="",
    path=TRIALS,
):
    """Append one row. n_variants: how many models, feature sets or settings this run compared."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "run_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_sha": _git("rev-parse", "--short", "HEAD"),
        "dirty": int(bool(_git("status", "--porcelain"))),
        "track": track,
        "script": script,
        "run": run,
        "config_hash": config_hash(config),
        "n_variants": int(n_variants),
        "primary_metric": primary_metric,
        "primary_value": primary_value,
        "notes": notes,
    }
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)
    return row
