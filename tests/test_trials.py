import csv

from lib.trials import COLUMNS, config_hash, log_trial


def test_config_hash_is_stable_and_order_free():
    assert config_hash({"a": 1, "b": 2}) == config_hash({"b": 2, "a": 1})
    assert config_hash({"a": 1}) != config_hash({"a": 2})
    assert len(config_hash("text: 1")) == 12


def test_log_trial_appends_rows_with_header_once(tmp_path):
    path = tmp_path / "trials.csv"
    log_trial("A", "x.py", "dev", {"k": 1}, 4, "qlike", 0.123, path=path)
    log_trial("A", "x.py", "dev", {"k": 2}, 4, "qlike", 0.120, path=path)
    with path.open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    assert list(rows[0].keys()) == COLUMNS
    assert rows[1]["n_variants"] == "4"
