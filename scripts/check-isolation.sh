#!/bin/sh
# Run the isolation probes inside a fresh trial container; exit 1 if any fail.
set -eu
cd "$(dirname "$0")/.."
exec uv run python -m harness.sandbox isolation "$@"
