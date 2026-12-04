#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
test -f .env.production || { echo "Missing .env.production" >&2; exit 1; }
mkdir -p backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUTPUT="backups/plantpulse-postgres-$STAMP.dump"
docker compose --env-file .env.production -f docker-compose.production.yml exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$OUTPUT"
test -s "$OUTPUT"
echo "Backup created: $OUTPUT"
echo "Copy it to encrypted off-host storage and test restoration regularly."
