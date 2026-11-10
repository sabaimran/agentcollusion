#!/bin/sh
# Generate the canonical synthetic Epic dataset and fixtures (seeded).
set -eu
cd "$(dirname "$0")/.."
exec uv run python -m datagen.gen_epic --seed "${SEED:-7}" --out world/data "$@"
