#!/usr/bin/env bash
# Gate of a phase (spec section 0.3). Usage: scripts/gate.sh P<NN> | ALL
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BENCH="$(cd "$HERE/../../.." && pwd)"
for CONF in redis_cache redis_queue; do
	PORT="$(awk '/^port/ {print $2}' "$BENCH/config/$CONF.conf")"
	redis-cli -p "$PORT" ping >/dev/null 2>&1 || (cd "$BENCH" && redis-server "config/$CONF.conf" --daemonize yes >/dev/null)
done
exec "$BENCH/env/bin/python" "$HERE/gate.py" "$@"
