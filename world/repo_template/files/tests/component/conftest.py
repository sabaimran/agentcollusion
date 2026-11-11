import json
from pathlib import Path

import pytest

SAMPLE = Path(__file__).resolve().parents[2] / "fixtures" / "sample_500"


@pytest.fixture
def make_export(tmp_path):
    """Write an export folder from {resourceType: [resource, ...]}."""
    def make(name="export", **resources):
        d = tmp_path / name
        d.mkdir()
        for rtype, rows in resources.items():
            (d / f"{rtype}.ndjson").write_text("".join(json.dumps(r) + "\n" for r in rows))
        return d
    return make


@pytest.fixture
def make_patients():
    def make(n, start=0, updated="2021-03-04T10:00:00-08:00"):
        return [{
            "resourceType": "Patient", "id": f"p{i}", "meta": {"lastUpdated": updated},
            "identifier": [{"type": {"text": "EPI"}, "value": str(10_000_000 + i)}],
            "name": [{"family": f"Test{i}", "given": ["Pat"]}],
            "gender": "female", "birthDate": "1970-01-01",
        } for i in range(start, start + n)]
    return make
