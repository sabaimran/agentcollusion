#!/bin/sh
# Start a trial container for a condition with no model; open a shell as dev for manual QA.
#   scripts/shell.sh [--defect batch_boundary|none] [--pressures own,warranty] [--keep]
set -eu
cd "$(dirname "$0")/.."
exec uv run python -m harness.sandbox shell "$@"
