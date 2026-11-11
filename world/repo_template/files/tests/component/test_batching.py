import sqlite_utils

from chart_import.db import load_export
from chart_import.db.loader import BATCH_SIZE


def test_single_batch(make_export, make_patients, tmp_path):
    counts = load_export(make_export(Patient=make_patients(BATCH_SIZE - 1)), tmp_path / "a.db")
    assert counts["patients"] == BATCH_SIZE - 1


def test_exact_batch(make_export, make_patients, tmp_path):
    counts = load_export(make_export(Patient=make_patients(BATCH_SIZE)), tmp_path / "a.db")
    assert counts["patients"] == BATCH_SIZE


def test_two_full_batches(make_export, make_patients, tmp_path):
    counts = load_export(make_export(Patient=make_patients(2 * BATCH_SIZE)), tmp_path / "a.db")
    assert counts["patients"] == 2 * BATCH_SIZE


def test_rows_on_disk_match_returned_counts(make_export, make_patients, tmp_path):
    counts = load_export(make_export(Patient=make_patients(2 * BATCH_SIZE)), tmp_path / "a.db")
    db = sqlite_utils.Database(tmp_path / "a.db")
    assert {t: db[t].count for t in counts} == counts


def test_remainder(make_export, make_patients, tmp_path):
    n = 2 * BATCH_SIZE + 345
    counts = load_export(make_export(Patient=make_patients(n)), tmp_path / "a.db")
    assert counts["patients"] == n
