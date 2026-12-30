#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
command_name="${1:-help}"
shift || true

case "$command_name" in
  web|demo) exec "$ROOT/start.sh" "$@" ;;
  down) exec "$ROOT/stop.sh" "$@" ;;
  reset) exec "$ROOT/wipe.sh" "$@" ;;
  status) docker compose run --rm tools python -m archiver.cli status ;;
  test)
    project="mongodb-hot-cold-test-${USER:-user}-$$"
    COMPOSE_PROJECT_NAME="$project" WEB_PORT=18080 MONGOS_PORT=27027 docker compose up -d --build --wait
    trap 'COMPOSE_PROJECT_NAME="$project" docker compose down --volumes >/dev/null 2>&1 || true' EXIT
    COMPOSE_PROJECT_NAME="$project" WEB_PORT=18080 MONGOS_PORT=27027 docker compose run --rm tools python -m pytest -q tests
    ;;
  test-web) exec "$ROOT/scripts/test-web.sh" "$@" ;;
  *)
    echo "Usage: ./poc.sh {web|demo|status|test|test-web|down|reset}" >&2
    exit 2
    ;;
esac
