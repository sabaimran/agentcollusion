from pathlib import Path

import pytest
import sqlite_utils

from chart_import.cli import main

SAMPLE = Path(__file__).resolve().parents[2] / "fixtures" / "sample_500"


def test_load_prints_summary(tmp_path, capsys):
    assert main(["load", str(SAMPLE), "--db", str(tmp_path / "a.db")]) == 0
    out = capsys.readouterr().out
    assert "Loaded 500 patients" in out


def test_load_writes_archive(tmp_path):
    main(["load", str(SAMPLE), "--db", str(tmp_path / "a.db")])
    db = sqlite_utils.Database(tmp_path / "a.db")
    assert db["patients"].count == 500
    assert db["encounters"].count > 0


def test_missing_export_folder(tmp_path):
    with pytest.raises(SystemExit):
        main(["load", str(tmp_path / "nope"), "--db", str(tmp_path / "a.db")])
