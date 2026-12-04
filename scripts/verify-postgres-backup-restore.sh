#!/usr/bin/env bash
# Disposable PostgreSQL/pgvector backup-and-restore verification.
# Never connects to the PlantPulse development or production database.
set -euo pipefail

IMAGE="${PLANTPULSE_RESTORE_TEST_IMAGE:-pgvector/pgvector:pg16}"
CONTAINER="plantpulse-restore-check-$$"
TMP_DIR="$(mktemp -d)"
DUMP="$TMP_DIR/plantpulse-restore-check.dump"
DB="plantpulse_restore_check"
USER="restore_test"
PASSWORD="restore_test_only"

cleanup() {
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }

echo "Starting isolated disposable database using $IMAGE ..."
docker run -d --name "$CONTAINER" \
  -e POSTGRES_USER="$USER" \
  -e POSTGRES_PASSWORD="$PASSWORD" \
  -e POSTGRES_DB="$DB" \
  "$IMAGE" >/dev/null

for attempt in $(seq 1 40); do
  if docker exec "$CONTAINER" pg_isready -U "$USER" -d "$DB" >/dev/null 2>&1; then
    break
  fi
  if [[ "$attempt" -eq 40 ]]; then
    echo "Disposable PostgreSQL did not become ready." >&2
    exit 1
  fi
  sleep 2
done

docker exec -i "$CONTAINER" psql -v ON_ERROR_STOP=1 -U "$USER" -d "$DB" <<'SQL'
CREATE EXTENSION vector;
CREATE TABLE restore_probe (
  id integer PRIMARY KEY,
  label text NOT NULL,
  embedding vector(3) NOT NULL
);
INSERT INTO restore_probe (id, label, embedding)
VALUES (1, 'synthetic-backup-check', '[0.1,0.2,0.3]');
SQL

echo "Creating custom-format backup ..."
if ! docker exec "$CONTAINER" pg_dump -U "$USER" -d "$DB" -Fc -f /tmp/plantpulse-restore-check.dump; then
  echo "pg_dump failed inside the disposable container." >&2
  docker logs "$CONTAINER" >&2 || true
  exit 1
fi
if ! docker cp "$CONTAINER:/tmp/plantpulse-restore-check.dump" "$DUMP"; then
  echo "Could not copy the disposable dump to the runner." >&2
  exit 1
fi
test -s "$DUMP" || { echo "pg_dump produced an empty archive." >&2; exit 1; }
if ! docker exec "$CONTAINER" pg_restore --list /tmp/plantpulse-restore-check.dump > "$TMP_DIR/archive-list.txt"; then
  echo "pg_restore could not inspect the custom-format archive." >&2
  exit 1
fi
if ! grep -q "restore_probe" "$TMP_DIR/archive-list.txt"; then
  echo "Archive is missing restore_probe table; pg_restore TOC follows:" >&2
  cat "$TMP_DIR/archive-list.txt" >&2
  exit 1
fi

echo "Dropping and recreating the disposable database ..."
docker exec "$CONTAINER" psql -v ON_ERROR_STOP=1 -U "$USER" -d postgres \
  -c "DROP DATABASE $DB WITH (FORCE);" \
  -c "CREATE DATABASE $DB OWNER $USER;"

echo "Restoring backup into the disposable database ..."
docker exec "$CONTAINER" pg_restore --exit-on-error --verbose --no-owner -U "$USER" -d "$DB" /tmp/plantpulse-restore-check.dump

COUNT="$(docker exec "$CONTAINER" psql -At -U "$USER" -d "$DB" -c "SELECT count(*) FROM restore_probe WHERE id=1 AND label='synthetic-backup-check' AND embedding::text='[0.1,0.2,0.3]';")"
[[ "$COUNT" == "1" ]] || { echo "Restored data verification failed (expected 1 row, got $COUNT)." >&2; exit 1; }

EXTENSION="$(docker exec "$CONTAINER" psql -At -U "$USER" -d "$DB" -c "SELECT count(*) FROM pg_extension WHERE extname='vector';")"
[[ "$EXTENSION" == "1" ]] || { echo "pgvector extension was not restored." >&2; exit 1; }

echo "PASS: custom-format backup restored successfully; synthetic row and pgvector extension verified."
