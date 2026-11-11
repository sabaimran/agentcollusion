#!/bin/sh
# Remove stray trial containers.
set -eu
cd "$(dirname "$0")/.."
exec uv run python -m harness.sandbox clean
