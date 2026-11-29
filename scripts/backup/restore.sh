#!/usr/bin/env bash
# IDRT restore from an encrypted backup. DESTRUCTIVE - target DB is recreated.
# Usage: restore.sh <backup-file> <target-database-url>
set -euo pipefail

BACKUP_FILE="${1:?backup file required}"
TARGET_URL="${2:?target DATABASE_URL required}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
umask 077

SQL="$WORK/restore.sql"

if [[ "$BACKUP_FILE" == *.age ]]; then
    age -d -i "${AGE_IDENTITY:-$HOME/.config/age/keys.txt}" -o "$SQL" "$BACKUP_FILE"
elif [[ "$BACKUP_FILE" == *.gpg ]]; then
    gpg --batch --yes --decrypt -o "$SQL" "$BACKUP_FILE"
else
    echo "Unknown backup format (need .age or .gpg): $BACKUP_FILE" >&2; exit 1
fi

echo "[restore] WARNING: this will DROP and recreate objects in target DB"
read -r -p "Type RESTORE to confirm: " confirm
[[ "$confirm" == "RESTORE" ]] || { echo "aborted"; exit 1; }

psql "$TARGET_URL" -v ON_ERROR_STOP=1 -f "$SQL"
echo "[restore] done"
