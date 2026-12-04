#!/usr/bin/env bash
# Disposable knowledge-volume archive and restore verification.
# Uses only a temporary directory and synthetic files; never mounts application volumes.
set -euo pipefail

TMP_DIR="$(mktemp -d)"
cleanup() { rm -rf "$TMP_DIR"; }
trap cleanup EXIT

SOURCE="$TMP_DIR/source"
RESTORED="$TMP_DIR/restored"
ARCHIVE="$TMP_DIR/knowledge-test.tar.gz"
mkdir -p "$SOURCE/manuals/motor" "$SOURCE/revisions"
printf '%s\n' 'SYNTHETIC TEST DOCUMENT - motor maintenance checklist' > "$SOURCE/manuals/motor/checklist.txt"
printf '%s\n' 'revision=1' 'status=approved' > "$SOURCE/revisions/metadata.txt"
# Include a binary payload to verify archives are not text-only.
printf '\001\002\003\004\377' > "$SOURCE/manuals/motor/sample.bin"

echo "Creating a synthetic knowledge-volume archive ..."
tar -czf "$ARCHIVE" -C "$SOURCE" .
test -s "$ARCHIVE"
(
  cd "$TMP_DIR"
  sha256sum "$(basename "$ARCHIVE")" > knowledge-test.tar.gz.sha256
)
echo "Verifying archive checksum ..."
(cd "$TMP_DIR" && sha256sum -c knowledge-test.tar.gz.sha256)

echo "Restoring into a separate disposable directory ..."
mkdir -p "$RESTORED"
tar -xzf "$ARCHIVE" -C "$RESTORED"
diff -r "$SOURCE" "$RESTORED"

SOURCE_HASH="$(cd "$SOURCE" && find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')"
RESTORED_HASH="$(cd "$RESTORED" && find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')"
[[ "$SOURCE_HASH" == "$RESTORED_HASH" ]] || { echo "Restored knowledge-volume content hash differs." >&2; exit 1; }

echo "PASS: synthetic knowledge-volume archive checksum and restored file contents verified."
