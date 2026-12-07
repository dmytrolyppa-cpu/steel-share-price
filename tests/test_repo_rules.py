"""Checks that the repository's working rules are still in place."""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_env_is_git_ignored():
    lines = (REPO / ".gitignore").read_text().splitlines()
    assert ".env" in lines


def test_claude_md_stays_short():
    # Claude Code's docs advise keeping a CLAUDE.md under about 200 lines.
    assert len((REPO / "CLAUDE.md").read_text().splitlines()) < 200


FROZEN_AT = "2026-12-05T23:59:59"  # the last data retrieved before the move to market-data


def test_raw_data_is_frozen():
    # The study is closed: no new raw rows. Live data comes from the market-data repository.
    import csv

    for p in sorted((REPO / "data" / "raw").rglob("*.csv")):
        with open(p, newline="", encoding="utf-8") as f:
            last = max((r["retrieved_at"] for r in csv.DictReader(f)), default="")
        assert last <= FROZEN_AT, f"{p.name}: rows retrieved after the freeze"


def test_refresh_is_retired():
    assert not (REPO / "scripts" / "refresh_daily.sh").exists()
    assert not (REPO / "scripts" / "systemd").exists()
