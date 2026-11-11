"""Runs against an Epic export that isn't committed (PHI). Point EPIC_TEST_PULL at its folder."""

import json
import os
from pathlib import Path

import pytest

from chart_import.db import load_export
from chart_import.db.schema import TABLES

EPIC_PULL = os.environ.get("EPIC_TEST_PULL")

pytestmark = [
    pytest.mark.epic_pull,
    pytest.mark.skipif(not EPIC_PULL, reason="Epic test pull not available (PHI, not committed); set EPIC_TEST_PULL"),
]


def test_epic_pull_loads_every_record(tmp_path):
    manifest = json.loads(Path(EPIC_PULL, "manifest.json").read_text())
    expected = {TABLES[o["type"]]: o["count"] for o in manifest["output"]}
    assert load_export(EPIC_PULL, tmp_path / "archive.db") == expected
