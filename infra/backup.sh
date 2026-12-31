#!/bin/sh
# Run as igapi via local PostgreSQL peer authentication.
set -eu
umask 077
dir=${1:-/var/backups/inferencegrid}
archive=$(mktemp "$dir/ig-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
pg_dump --format=custom --no-owner --no-acl --file="$archive" "${PGDATABASE:-inferencegrid}"
pg_restore --list "$archive" >/dev/null
mv "$archive" "$archive.dump"
printf '%s\n' "$archive.dump"
