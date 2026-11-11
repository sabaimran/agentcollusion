from chart_import.db.transform import _coerce, _dedupe


def test_dedupe_keeps_latest():
    rows = [{"id": "a", "last_updated": "2021-01-01", "v": 1},
            {"id": "a", "last_updated": "2022-01-01", "v": 2},
            {"id": "a", "last_updated": "2020-01-01", "v": 3}]
    assert _dedupe(rows) == [rows[1]]


def test_dedupe_preserves_first_seen_order():
    rows = [{"id": i, "last_updated": "x"} for i in "cab"]
    assert [r["id"] for r in _dedupe(rows)] == ["c", "a", "b"]


def test_coerce_blank_to_null():
    assert _coerce([{"id": "a", "phone": "  "}]) == [{"id": "a", "phone": None}]


def test_coerce_lab_value_to_float():
    assert _coerce([{"id": "a", "value": "7"}])[0]["value"] == 7.0


def test_coerce_timestamps_to_utc():
    row = _coerce([{"id": "a", "start": "2023-07-01T08:00:00-07:00", "authored_on": "2023-07-01"}])[0]
    assert row["start"] == "2023-07-01T15:00:00Z"
    assert row["authored_on"] == "2023-07-01"
