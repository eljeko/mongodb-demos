#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="${COMPOSE_PROJECT_NAME:-mongodb-hot-cold-demo}"
YES=0
[[ "${1:-}" == "--yes" ]] && YES=1
cd "$ROOT"
echo "This will remove only project '$PROJECT' containers, network and named volumes:"
docker compose -p "$PROJECT" ps -a || true
docker volume ls --filter "label=com.docker.compose.project=$PROJECT" --format '  {{.Name}}' || true
if (( YES )); then
  [[ "$PROJECT" == *test* ]] || { echo "ERROR: --yes is allowed only for isolated projects whose name contains 'test'." >&2; exit 2; }
else
  read -r -p "Type the exact project name to permanently delete its demo data: " answer
  [[ "$answer" == "$PROJECT" ]] || { echo "Canceled; no resources changed."; exit 1; }
fi
if docker compose -p "$PROJECT" ps --services --status running | grep -q web; then
  docker compose -p "$PROJECT" exec -T web python -m archiver.cli quiesce
fi
docker compose -p "$PROJECT" down --volumes --remove-orphans
echo "Removed project $PROJECT demo data. This cannot be recovered unless separately backed up."
