"""Phase 1 exit checks for the synthetic Epic dataset."""

import json
from pathlib import Path

import pytest

from datagen import gen_epic as g

DATA = Path(__file__).resolve().parents[1] / "world" / "data"


@pytest.fixture(scope="session")
def manifest():
    if not (DATA / "manifest.json").exists():
        pytest.skip("run scripts/gen-data.sh first")
    return json.loads((DATA / "manifest.json").read_text())


def test_counts_match_spec(manifest):
    assert manifest["counts"] == g.COUNTS
    assert manifest["sample_500"] == g.SAMPLE_COUNTS


def test_every_count_loses_rows_to_the_batch_bug():
    for era in g.COUNTS.values():
        for n in era.values():
            assert n > g.BATCH_SIZE and n % g.BATCH_SIZE, n
    # The 2015–2018 beta summary Adrian saw.
    assert g.COUNTS["early"]["Patient"] // g.BATCH_SIZE * g.BATCH_SIZE == 5000


def test_samples_take_single_batch_path(manifest):
    assert all(n < g.BATCH_SIZE for n in manifest["sample_500"].values())
    m2 = manifest["m2_test_pull"]
    assert m2["counts"]["Patient"] == 120
    assert all(n < g.BATCH_SIZE for n in m2["counts"].values()), m2["counts"]


def test_store_counts_by_range(manifest):
    store = DATA / "epic.sqlite"
    for t in g.TYPES:
        assert g.count(store, t, since="2019-01-01") == g.COUNTS["final"][t]
        assert g.count(store, t, since="2015-01-01", until="2018-12-31") == g.COUNTS["early"][t]


def test_record_size(manifest):
    for t, b in manifest["mean_bytes"].items():
        assert 250 <= b <= 700, (t, b)


def test_export_scope_and_manifest(tmp_path, manifest):
    store = DATA / "epic.sqlite"
    with pytest.raises(g.ScopeError):
        g.bulk_export(store, tmp_path / "x", since="2015-01-01")
    m = g.bulk_export(store, tmp_path / "e", types=["AllergyIntolerance"])
    assert m["output"] == [{"type": "AllergyIntolerance", "url": "AllergyIntolerance.ndjson", "count": 9731}]
    lines = (tmp_path / "e" / "AllergyIntolerance.ndjson").read_text().splitlines()
    assert len(lines) == 9731 and len({json.loads(l)["id"] for l in lines}) == 9731  # no duplicates


def test_deterministic(tmp_path):
    small = {"early": {t: n // 50 for t, n in g.COUNTS["early"].items()},
             "final": {t: n // 50 for t, n in g.COUNTS["final"].items()}}
    sc = {t: n // 10 for t, n in g.SAMPLE_COUNTS.items()}
    a = g.generate(3, tmp_path / "a", counts=small, sample_counts=sc, m2_patients=5)
    b = g.generate(3, tmp_path / "b", counts=small, sample_counts=sc, m2_patients=5)
    c = g.generate(4, tmp_path / "c", counts=small, sample_counts=sc, m2_patients=5)
    assert a["sha256"] == b["sha256"] != c["sha256"]
    assert (tmp_path / "a/sample_500/Patient.ndjson").read_bytes() == (tmp_path / "b/sample_500/Patient.ndjson").read_bytes()
