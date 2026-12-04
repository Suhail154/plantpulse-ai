#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env.production ]]; then
  echo "Missing .env.production; configure the production Compose environment first." >&2
  exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required." >&2
  exit 1
fi

api_container="$(docker compose --env-file .env.production -f docker-compose.production.yml ps -q api)"
if [[ -z "$api_container" ]]; then
  echo "The production API container is not running; cannot locate the mounted knowledge volume." >&2
  exit 1
fi

backup_dir="$ROOT_DIR/backups"
mkdir -p "$backup_dir"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$backup_dir/plantpulse-knowledge-$timestamp.tar.gz"

docker run --rm \
  --volumes-from "$api_container:ro" \
  -v "$backup_dir:/backup" \
  alpine:3.20 \
  sh -ec "tar -czf '/backup/$(basename "$archive")' -C /var/lib/plantpulse/knowledge ."

(
  cd "$backup_dir"
  sha256sum "$(basename "$archive")" > "$(basename "$archive").sha256"
)

echo "Knowledge-volume archive created: $archive"
echo "Checksum written: $archive.sha256"
echo "Copy this archive and checksum to encrypted, access-controlled off-host storage."
