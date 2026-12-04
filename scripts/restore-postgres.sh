#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
DUMP="${1:-}"
if [[ -z "$DUMP" || ! -s "$DUMP" ]]; then
  echo "Usage: bash scripts/restore-postgres.sh backups/plantpulse-postgres-YYYYMMDDTHHMMSSZ.dump" >&2
  exit 2
fi
echo "WARNING: this replaces objects in the configured PlantPulse database."
read -r -p "Type RESTORE to continue: " CONFIRM
[[ "$CONFIRM" == "RESTORE" ]] || { echo "Cancelled."; exit 1; }
docker compose --env-file .env.production -f docker-compose.production.yml exec -T db sh -c 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$DUMP"
echo "Restore command completed. Verify application health and data before reopening access."
