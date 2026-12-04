"""Reading the append-only raw files."""

from __future__ import annotations

import pandas as pd


def latest(df: pd.DataFrame, key) -> pd.DataFrame:
    """Keep the latest retrieved_at per key: the rule every reader of data/raw/ uses.

    Raw files are append-only; a changed value (for example an adj_close restated by a
    dividend) is appended as a new row with a newer retrieved_at.
    """
    return df.sort_values("retrieved_at", kind="mergesort").drop_duplicates(subset=key, keep="last")


def read_latest(path, key, **kwargs) -> pd.DataFrame:
    """Read a raw CSV as text and keep the latest version per key."""
    df = pd.read_csv(path, dtype=str, **kwargs)
    return latest(df, key)
