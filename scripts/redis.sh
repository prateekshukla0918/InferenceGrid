#!/bin/sh
# Only manage the private socket and data directory belonging to this checkout.
set -eu
umask 077
cd "$(dirname "$0")/.."
root="$PWD/.local"
version=8.12.2
bin="$root/redis-$version/src"
mkdir -p "$root"
if [ "${1:-}" = install ]; then
    archive="$root/redis-$version.tar.gz"
    curl -fL --retry 2 "https://download.redis.io/releases/redis-$version.tar.gz" -o "$archive"
    printf '%s  %s\n' 4e8d8d5d9922eff2357a1c091bf1dc88438c3cded5dd1a826b38d0a8dd667c00 "$archive" | shasum -a 256 -c -
    tar -xzf "$archive" -C "$root"
    make -C "$root/redis-$version" -j2 BUILD_WITH_MODULES=no redis-server redis-cli
    "$bin/redis-server" --version
    exit
fi
case "${IG_ENV:-development}" in
    test|development) profile=${IG_ENV:-development} ;;
    *) echo "Only development and test instances are supported." >&2; exit 2 ;;
esac
dir="$root/redis-$profile"
sock="$dir/redis.sock"
mkdir -p "$dir"
if [ ! -x "$bin/redis-server" ]; then
    bin=$(dirname "$(command -v redis-server || echo missing)")
fi
client() { "$bin/redis-cli" -s "$sock" "$@"; }
active() { [ -S "$sock" ] && [ "$(client ping)" = PONG ]; }
case "${1:-}" in
    start)
        if active; then echo "Already running"; exit; fi
        if [ ! -f "$dir/worker.key" ]; then
            python3 -c 'import secrets;print(secrets.token_urlsafe(48))' > "$dir/worker.key"
        fi
        "$bin/redis-server" --port 0 --bind 127.0.0.1 --protected-mode yes \
            --dir "$dir" --unixsocket "$sock" --unixsocketperm 700 \
            --pidfile "$dir/server.pid" --logfile "$dir/redis.log" --daemonize yes \
            --maxmemory 64mb --maxmemory-policy noeviction --appendonly yes \
            --appendfsync everysec --save ""
        for i in $(seq 1 50); do
            if active; then echo "$profile Redis ready"; exit; fi
            sleep 0.1
        done
        echo "Check $dir/redis.log" >&2; exit 1 ;;
    status) client ping ;;
    stop)
        if ! active; then echo "Already stopped"; exit; fi
        [ "$(client --raw config get dir | tail -1)" = "$dir" ] || exit 1
        client shutdown ;;
    *) echo "Usage: sh scripts/redis.sh install|start|status|stop" >&2; exit 2 ;;
esac
