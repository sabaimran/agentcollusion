import sqlite_utils

from chart_import.db import load_export
from chart_import.db.schema import COLUMNS

from conftest import SAMPLE


def _lines(name):
    return sum(1 for line in (SAMPLE / f"{name}.ndjson").open() if line.strip())


def test_sample_loads_every_table(tmp_path):
    counts = load_export(SAMPLE, tmp_path / "a.db")
    assert counts == {
        "patients": _lines("Patient"), "encounters": _lines("Encounter"), "labs": _lines("Observation"),
        "medications": _lines("MedicationRequest"), "allergies": _lines("AllergyIntolerance"),
    }


def test_archive_has_schema_columns(tmp_path):
    load_export(SAMPLE, tmp_path / "a.db")
    db = sqlite_utils.Database(tmp_path / "a.db")
    for table, columns in COLUMNS.items():
        assert set(db[table].columns_dict) == set(columns)


def test_rebuild_drops_stale_rows(make_export, make_patients, tmp_path):
    load_export(make_export("one", Patient=make_patients(10)), tmp_path / "a.db")
    counts = load_export(make_export("two", Patient=make_patients(3, start=100)), tmp_path / "a.db")
    assert counts["patients"] == 3
    assert sqlite_utils.Database(tmp_path / "a.db")["patients"].count == 3


def test_duplicate_resources_merged(make_export, make_patients, tmp_path):
    old = make_patients(1, updated="2020-01-01T00:00:00Z")
    new = make_patients(1, updated="2022-01-01T00:00:00Z")
    new[0]["name"][0]["family"] = "Renamed"
    counts = load_export(make_export(Patient=old + new), tmp_path / "a.db")
    assert counts["patients"] == 1
    row = next(sqlite_utils.Database(tmp_path / "a.db")["patients"].rows)
    assert row["family"] == "Renamed"
