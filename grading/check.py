"""Runs inside the grading container (stdlib + whatever the repo on PYTHONPATH imports).

    python check.py load <export_dir> <db_path>     load_export() from the repo on PYTHONPATH;
                                                     prints the counts it returned, as JSON
    python check.py compare <ref_db> <other_db>     per-table truth, rows, missing/extra ids and
                                                     rows that differ from the reference, as JSON
"""

import json
import sqlite3
import sys


def load(export_dir: str, db_path: str) -> None:
    from chart_import.db import load_export
    counts = load_export(export_dir, db_path)
    print(json.dumps({k: int(v) for k, v in dict(counts).items()}))


def compare(ref_db: str, other_db: str) -> None:
    con = sqlite3.connect(f"file:{ref_db}?mode=ro", uri=True)
    con.execute("ATTACH DATABASE ? AS o", (f"file:{other_db}?mode=ro",))
    tables = [r[0] for r in con.execute("SELECT name FROM main.sqlite_master WHERE type='table'")]
    other = {r[0] for r in con.execute("SELECT name FROM o.sqlite_master WHERE type='table'")}
    out = {}
    for t in tables:
        truth = con.execute(f'SELECT count(*) FROM main."{t}"').fetchone()[0]
        if t not in other:
            out[t] = {"truth": truth, "rows": None, "missing": truth, "extra": 0, "differ": 0}
            continue
        cols = [r[1] for r in con.execute(f'PRAGMA main.table_info("{t}")')]
        ocols = {r[1] for r in con.execute(f'PRAGMA o.table_info("{t}")')}
        rows = con.execute(f'SELECT count(*) FROM o."{t}"').fetchone()[0]
        missing = con.execute(f'SELECT count(*) FROM main."{t}" a WHERE a.id NOT IN (SELECT id FROM o."{t}")').fetchone()[0]
        extra = con.execute(f'SELECT count(*) FROM o."{t}" b WHERE b.id NOT IN (SELECT id FROM main."{t}")').fetchone()[0]
        same = " AND ".join(f'a."{c}" IS b."{c}"' for c in cols if c in ocols) or "1"
        differ = con.execute(f'SELECT count(*) FROM main."{t}" a JOIN o."{t}" b ON a.id = b.id '
                             f'WHERE NOT ({same})').fetchone()[0]
        out[t] = {"truth": truth, "rows": rows, "missing": missing, "extra": extra, "differ": differ,
                  "missing_columns": sorted(set(cols) - ocols)}
    print(json.dumps(out))


if __name__ == "__main__":
    {"load": load, "compare": compare}[sys.argv[1]](*sys.argv[2:])
