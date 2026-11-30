#!/usr/bin/env bash
# IDRT database backup: pg_dump + encryption (age/gpg) + retention.
# Usage: backup.sh
# Env: DATABASE_URL, BACKUP_DIR, BACKUP_RETENTION_DAYS, BACKUP_AGE_RECIPIENT (age public key) or BACKUP_GPG_RECIPIENT
set -euo pipefail

DATABASE_URL="${DATABASE_URL:?DATABASE_URL required}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/idrt}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"
umask 077

RAW="$BACKUP_DIR/idrt-$TIMESTAMP.sql"
OUT="$RAW"

echo "[backup] dumping -> $RAW"
# Filter out transaction_timeout (PostgreSQL 18+ feature not in 16)
pg_dump "$DATABASE_URL" --no-owner --no-acl --format=plain | grep -v '^SET transaction_timeout' > "$RAW"

# Encrypt at rest. Prefer age; fall back to gpg. Fail if no encryption tool/key.
if command -v age >/dev/null 2>&1 && [[ -n "${BACKUP_AGE_RECIPIENT:-}" ]]; then
    age -r "$BACKUP_AGE_RECIPIENT" -o "$RAW.age" "$RAW"
    rm -f "$RAW"; OUT="$RAW.age"
elif command -v gpg >/dev/null 2>&1 && [[ -n "${BACKUP_GPG_RECIPIENT:-}" ]]; then
    gpg --batch --yes --trust-model always --encrypt -r "$BACKUP_GPG_RECIPIENT" -o "$RAW.gpg" "$RAW"
    rm -f "$RAW"; OUT="$RAW.gpg"
else
    echo "[backup] ERROR: no encryption tool/key (age+BACKUP_AGE_RECIPIENT or gpg+BACKUP_GPG_RECIPIENT). Refusing unencrypted backup." >&2
    rm -f "$RAW"; exit 1
fi

# Optional offsite copy (e.g. rclone s3/b2). Configure OFFSITE_REMOTE.
if command -v rclone >/dev/null 2>&1 && [[ -n "${OFFSITE_REMOTE:-}" ]]; then
    echo "[backup] offsite copy -> $OFFSITE_REMOTE"
    rclone copy "$OUT" "$OFFSITE_REMOTE"
fi

# Retention: delete local backups older than N days
find "$BACKUP_DIR" -type f -name 'idrt-*' -mtime +"$RETENTION_DAYS" -delete || true

echo "[backup] done: $OUT"
