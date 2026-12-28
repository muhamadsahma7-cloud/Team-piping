#!/usr/bin/env bash
# Encrypted off-site backup of the app's data: the `public` schema (the first
# project's spools, reports, drawings, ... and everybody's sign-ins) and one
# `proj_...` schema for each project added in the app (streamlit_app/projects.py).
# Run nightly by .github/workflows/db-backup.yml; restore steps: supabase/BACKUP.md
#
#   DATABASE_URL       Supabase session-pooler URL (the one in the app's Secrets)
#   BACKUP_PASSPHRASE  encrypts the file; without it the backup can't be opened
#   OUT_DIR            where to write the .dump.gpg (default: backup)
#
# The repo is public, so its Actions logs are too: print nothing about the data.
set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL is not set}"
: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is not set - refusing to make an unencrypted backup}"
if [ "${#BACKUP_PASSPHRASE}" -lt 16 ]; then
  echo "BACKUP_PASSPHRASE is shorter than 16 characters - use a longer one." >&2
  exit 1
fi

OUT_DIR="${OUT_DIR:-backup}"
mkdir -p "$OUT_DIR"
stamp="$(TZ=Asia/Kuala_Lumpur date +%Y%m%d_%H%M)"
plain="$OUT_DIR/team_piping_${stamp}.dump"
enc="$plain.gpg"
trap 'rm -f "$plain"' EXIT          # the unencrypted dump never outlives this script

# custom format = compressed, and pg_restore can restore all or single tables
pg_dump --dbname="$DATABASE_URL" --schema=public --schema='proj_*' --no-owner --no-privileges \
        --format=custom --file="$plain"

printf '%s' "$BACKUP_PASSPHRASE" | gpg --batch --yes --quiet --pinentry-mode loopback \
    --passphrase-fd 0 --symmetric --cipher-algo AES256 --output "$enc" "$plain"

# a dump that small means something went wrong
size=$(wc -c < "$enc")
if [ "$size" -lt 1024 ]; then
  echo "Backup is only $size bytes - treating it as failed." >&2
  exit 1
fi
echo "Wrote $(basename "$enc") ($(( size / 1024 )) KB, encrypted)."
