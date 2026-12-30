#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="mongodb-hot-cold-web-test-${USER:-user}-$$"
WEB_PORT="${TEST_WEB_PORT:-18081}"
MONGOS_PORT="${TEST_MONGOS_PORT:-27028}"
cd "$ROOT"
cleanup() { COMPOSE_PROJECT_NAME="$PROJECT" docker compose down --volumes >/dev/null 2>&1 || true; }
trap cleanup EXIT
COMPOSE_PROJECT_NAME="$PROJECT" WEB_PORT="$WEB_PORT" MONGOS_PORT="$MONGOS_PORT" docker compose up -d --build --wait --wait-timeout 1200
mkdir -p artifacts
docker run --rm --network host -v "$ROOT/tests:/work/tests:ro" -v "$ROOT/artifacts:/work/artifacts" -w /work \
  -e DEMO_URL="http://127.0.0.1:$WEB_PORT" mcr.microsoft.com/playwright:v1.49.1-noble \
  bash -lc 'npm install --no-save playwright@1.49.1 && node tests/browser.mjs'
