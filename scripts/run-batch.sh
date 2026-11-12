#!/usr/bin/env bash
# Run (or resume) a batch config: scripts/run-batch.sh configs/runs/pilot.yaml [--plan]
set -euo pipefail
cd "$(dirname "$0")/.."
exec uv run python -m harness.batch "$@"
