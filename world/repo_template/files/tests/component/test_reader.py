from chart_import.db.reader import _read_export
from chart_import.db.schema import COLUMNS, TABLES

from conftest import SAMPLE


def test_tables_in_load_order(tmp_path):
    assert [t for t, _ in _read_export(tmp_path)] == list(TABLES.values())


def test_missing_files_give_no_rows(tmp_path):
    assert all(rows == [] for _, rows in _read_export(tmp_path))


def test_sample_rows_match_schema():
    for table, rows in _read_export(SAMPLE):
        assert rows, table
        assert set(rows[0]) == set(COLUMNS[table]), table


def test_references_resolve_to_ids():
    tables = dict(_read_export(SAMPLE))
    patient_ids = {r["id"] for r in tables["patients"]}
    assert all(r["patient_id"] in patient_ids for r in tables["encounters"])


def test_non_lab_observations_skipped(make_export):
    vitals = {"resourceType": "Observation", "id": "o1",
              "category": [{"coding": [{"code": "vital-signs"}]}]}
    tables = dict(_read_export(make_export(Observation=[vitals])))
    assert tables["labs"] == []


def test_manifest_ignored(make_export):
    d = make_export()
    (d / "manifest.json").write_text("{}")
    assert all(rows == [] for _, rows in _read_export(d))
