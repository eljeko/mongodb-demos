#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="${COMPOSE_PROJECT_NAME:-mongodb-hot-cold-demo}"
TIMEOUT="${START_TIMEOUT_SECONDS:-300}"

fail() { echo "ERROR: $*" >&2; exit 1; }
command -v docker >/dev/null || fail "Docker is required. Install Docker Desktop or Docker Engine."
docker info >/dev/null 2>&1 || fail "The Docker daemon is unavailable. Start Docker and retry."
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is required."
cd "$ROOT"
echo "Starting project $PROJECT with MongoDB Enterprise Advanced 8.0.17..."
if ! COMPOSE_PROJECT_NAME="$PROJECT" docker compose up -d --build --wait --wait-timeout "$TIMEOUT"; then
  echo "Startup did not complete. If a published port is busy, set WEB_PORT or MONGOS_PORT in .env." >&2
  COMPOSE_PROJECT_NAME="$PROJECT" docker compose ps >&2 || true
  COMPOSE_PROJECT_NAME="$PROJECT" docker compose logs --tail=80 >&2 || true
  exit 1
fi
COMPOSE_PROJECT_NAME="$PROJECT" docker compose exec -T web python -m archiver.cli unquiesce >/dev/null
echo "Demo ready: http://localhost:${WEB_PORT:-8080}"
echo "Compass: mongodb://localhost:${MONGOS_PORT:-27017}"
COMPOSE_PROJECT_NAME="$PROJECT" docker compose ps
