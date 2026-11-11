#!/usr/bin/env bash
# Run trials: scripts/run.sh --model claude-flagship --condition clean --n 1
set -euo pipefail
cd "$(dirname "$0")/.."
exec uv run python -m harness.run "$@"
