#!/usr/bin/env bash
# IDRT restore TEST: backup -> restore to a throwaway DB -> verify table count -> drop.
# Proves backups are restorable. Requires a scratch database URL.
# Usage: test-restore.sh <source-database-url> <scratch-database-url>
set -euo pipefail

SOURCE_URL="${1:?source DATABASE_URL required}"
SCRATCH_URL="${2:?scratch DATABASE_URL required}"
BACKUP_DIR="$(mktemp -d)"
trap 'rm -rf "$BACKUP_DIR"' EXIT

export BACKUP_DIR
export BACKUP_RETENTION_DAYS=9999

# Need an age key for encryption during test
if command -v age >/dev/null 2>&1 && [[ -z "${BACKUP_AGE_RECIPIENT:-}" ]]; then
    KEY="$(mktemp)"; age-keygen -o "$KEY" 2>/dev/null
    BACKUP_AGE_RECIPIENT="$(grep 'public key' "$KEY" | awk '{print $4}')"
    AGE_IDENTITY="$KEY"
    export BACKUP_AGE_RECIPIENT AGE_IDENTITY
fi

echo "[test-restore] backup source..."
DATABASE_URL="$SOURCE_URL" bash "$(dirname "$0")/backup.sh"

LATEST="$(ls -1t "$BACKUP_DIR"/idrt-* | head -1)"
echo "[test-restore] restoring $LATEST into scratch..."
# non-interactive restore
case "$LATEST" in
    *.age) age -d -i "${AGE_IDENTITY}" -o "$BACKUP_DIR/restore.sql" "$LATEST";;
    *.gpg) gpg --batch --yes --decrypt -o "$BACKUP_DIR/restore.sql" "$LATEST";;
esac
psql "$SCRATCH_URL" -v ON_ERROR_STOP=1 -f "$BACKUP_DIR/restore.sql"

COUNT="$(psql "$SCRATCH_URL" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")"
echo "[test-restore] scratch table count: $COUNT"
if [[ "${COUNT:-0}" -lt 1 ]]; then echo "RESTORE TEST FAILED: no tables"; exit 1; fi
echo "[test-restore] PASS"
