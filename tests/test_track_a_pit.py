"""Point in time (research protocol rule 5): Track A features recomputed from data cut at the
month's last trading day must equal the stored values. Needs data/processed/panel_daily.csv
(git-ignored), so it is skipped in CI."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "features" / "build_track_a.py"
PANEL = REPO / "data" / "processed" / "panel_daily.csv"
COLS = [
    "rv",
    "rv_cc",
    "dd",
    "idx_rv",
    "hrc_rv",
    "ore_rv",
    "hrc_absret",
    "hrc_ret",
    "log_vix",
    "baa",
    "release",
]


def _module():
    spec = importlib.util.spec_from_file_location("build_track_a", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(not PANEL.exists(), reason="panel_daily.csv not built")
def test_features_match_data_cut_at_month_end():
    mod = _module()
    full, _ = mod.build()
    for month in ["2016-06", "2020-03", "2023-11"]:
        cutoff = full.loc[full.month == month, "last_date"].max()
        cut, _ = mod.build(cutoff=cutoff)
        a = full[full.month == month].set_index("ticker")[COLS].sort_index()
        b = cut[cut.month == month].set_index("ticker")[COLS].sort_index()
        assert list(a.index) == list(b.index)
        np.testing.assert_allclose(a.values.astype(float), b.values.astype(float), rtol=1e-12, equal_nan=True)
