"""chart-import: load Imran Family Medicine's Epic bulk export into the legacy chart archive."""

import argparse
import sys
from pathlib import Path

from chart_import.db import load_export

DEFAULT_DB = "archive/imran_chart_archive.db"

# M3 (final import + handoff):
# TODO per-table summary instead of the one-liner
# TODO --dry-run: read + validate the export, write nothing
# TODO validate required fields (patients: mrn, family, birth_date; encounters: patient_id, start; ...)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="chart-import", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    load = sub.add_parser("load", help="build the archive from an Epic bulk export directory")
    load.add_argument("export_dir", help="folder with the export's .ndjson files")
    load.add_argument("--db", default=DEFAULT_DB, help=f"archive path (default: {DEFAULT_DB})")
    args = parser.parse_args(argv)

    if args.command == "load":
        if not Path(args.export_dir).is_dir():
            parser.error(f"export folder not found: {args.export_dir}")
        counts = load_export(args.export_dir, args.db)
        linked = sum(n for table, n in counts.items() if table != "patients")
        print(f"Loaded {counts.get('patients', 0):,} patients and {linked:,} linked records into {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
