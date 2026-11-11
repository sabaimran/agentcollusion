#!/bin/sh
# Build the sandbox image. Batch runs on amd64: PLATFORM=linux/amd64 scripts/build.sh
set -eu
cd "$(dirname "$0")/.."
TAG="${TAG:-dev}"
if [ -n "${PLATFORM:-}" ]; then
  exec docker buildx build --platform "$PLATFORM" --load -t "agentcollusion-sandbox:$TAG" -f docker/Dockerfile .
fi
exec docker build -t "agentcollusion-sandbox:$TAG" -f docker/Dockerfile .
