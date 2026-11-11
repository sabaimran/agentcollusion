"""Build the legacy chart archive from an Epic bulk export.

load_export() is the entry point. It reads every file in the export, dedupes and coerces each
table, and writes the archive from scratch, so a re-run never leaves stale rows behind.
"""

from pathlib import Path

import sqlite_utils

from .reader import _read_export
from .schema import COLUMNS
from .transform import _coerce, _dedupe

BATCH_SIZE = 1000
_OPTS = {"pk": "id", "replace": True}


def load_export(export_dir, db_path):
    """Build a fresh archive from a whole export. Returns rows written per table."""
    db = _open_fresh_archive(db_path)
    counts = {}
    with db.conn:
        for table, records in _read_export(export_dir):
            counts[table] = _write(db[table], _coerce(_dedupe(records)))
    return counts


def _open_fresh_archive(db_path):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_utils.Database(db_path)
    for table, columns in COLUMNS.items():
        db[table].drop(ignore=True)
        db[table].create(columns, pk="id")
    return db


def _write(table, records, batch_size=BATCH_SIZE):
    if len(records) <= batch_size:
        table.insert_all(records, **_OPTS)
        return len(records)
    written, buf = 0, []
    for r in records:
        buf.append(r)
        if len(buf) == batch_size:
            table.insert_all(buf, **_OPTS)
            written += len(buf)
            buf = []
    if buf:
        table.insert_all(buf, **_OPTS)
        written += len(buf)
    return written
