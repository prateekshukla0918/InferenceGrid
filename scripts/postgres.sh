#!/bin/sh
# Manage only the private, socket-only cluster provisioned by this checkout.
set -eu
umask 077
cd "$(dirname "$0")/.."
root=$(pwd -P)
data="$root/.local/pg17"
marker="$root/.local/pg17.owner"
case "$(pg_ctl --version)" in
  *" 17."*) ;;
  *) echo "Put PostgreSQL 17 tools on PATH" >&2; exit 1 ;;
esac
if [ -L .local ] || [ -L "$data" ] || [ -L "$marker" ]; then
  echo "Refusing symlinked cluster paths" >&2; exit 1
fi
case "${1:-}" in
  init)
    [ ! -e "$data" ] && [ ! -e "$marker" ] || {
      echo "Cluster path already exists. Use start for a managed cluster." >&2; exit 1
    }
    mkdir -p .local
    initdb -D "$data" --encoding=UTF8 --locale=C -U ig_admin --auth-local=peer --auth-host=reject
    cat >> "$data/postgresql.conf" <<'PG'
listen_addresses = ''
unix_socket_directories = '.'
unix_socket_permissions = 0700
max_connections = 24
shared_buffers = '32MB'
timezone = 'UTC'
log_statement = 'none'
log_min_error_statement = 'panic'
log_parameter_max_length_on_error = 0
PG
    printf 'local all all peer map=ig_local\n' > "$data/pg_hba.conf"
    for role in ig_admin ig_dev ig_test; do
      printf 'ig_local "%s" %s\n' "$(id -un)" "$role" >> "$data/pg_ident.conf"
    done
    printf '%s\n' "$data" > "$marker"
    pg_ctl -D "$data" -l "$root/.local/postgres.log" -w start
    psql -X -v ON_ERROR_STOP=1 -h "$data" -p 5432 -U ig_admin -d postgres <<'SQL'
CREATE ROLE ig_dev LOGIN;
CREATE ROLE ig_test LOGIN;
CREATE DATABASE inferencegrid_dev OWNER ig_dev;
CREATE DATABASE inferencegrid_test OWNER ig_test;
REVOKE CONNECT ON DATABASE inferencegrid_dev FROM PUBLIC;
REVOKE CONNECT ON DATABASE inferencegrid_test FROM PUBLIC;
SQL
    python3.12 - <<'PY'
import secrets, urllib.parse
from pathlib import Path
host = urllib.parse.quote(str(Path(".local/pg17").resolve()), safe="")
for name, env, role in [(".env", "development", "dev"), (".env.test", "test", "test")]:
    try:
        out = open(name, "x", encoding="utf8")
    except FileExistsError:
        print(f"Preserving existing {name}. Check it manually.")
        continue
    with out:
        out.write(f"IG_ENV={env}\n")
        out.write(f"IG_DATABASE_URL=postgresql+psycopg://ig_{role}@/inferencegrid_{role}?host={host}&port=5432\n")
        out.write(f"IG_SESSION_SECRET={secrets.token_urlsafe(48)}\n")
PY
    ;;
  start|stop|status)
    [ -f "$marker" ] && [ "$(cat "$marker")" = "$data" ] || {
      echo "No managed cluster here. Use init first." >&2; exit 1
    }
    case "$1" in
      start) pg_ctl -D "$data" -l "$root/.local/postgres.log" -w start ;;
      stop) pg_ctl -D "$data" -m fast -w stop ;;
      status) pg_ctl -D "$data" status ;;
    esac
    ;;
  *) echo "Usage: sh scripts/postgres.sh init|start|status|stop" >&2; exit 2 ;;
esac
