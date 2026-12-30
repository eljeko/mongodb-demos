#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="${COMPOSE_PROJECT_NAME:-mongodb-hot-cold-demo}"
cd "$ROOT"
if ! docker compose -p "$PROJECT" ps --services --status running | grep -q .; then
  echo "Project $PROJECT is already stopped. Data volumes are preserved."
  exit 0
fi
echo "Blocking new jobs and waiting for a safe batch boundary..."
docker compose -p "$PROJECT" exec -T web python -m archiver.cli quiesce
docker compose -p "$PROJECT" stop --timeout "${STOP_TIMEOUT_SECONDS:-60}"
echo "Stopped $PROJECT. Containers and all demo data are preserved."
