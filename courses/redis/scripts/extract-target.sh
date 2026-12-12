#!/bin/sh
# Rebuild courses/redis/target/ (not committed): the Redis source tree at the version
# the course pins (redis.conf, src/, tests/), and the redis-py client the lessons use.
# Sources: download.redis.io (or an internal mirror in REDIS_SRC_URL) and the pip index.
set -e
V="${REDIS_VERSION:-8.2.13}"
PY="${REDIS_PY_VERSION:-8.2.0}"
T="$(cd "$(dirname "$0")/.." && pwd)/target"
URL="${REDIS_SRC_URL:-https://download.redis.io/releases/redis-$V.tar.gz}"
rm -rf "$T"; mkdir -p "$T"
tmp=$(mktemp -d)
curl -fsSL "$URL" -o "$tmp/redis.tgz"
tar -xzf "$tmp/redis.tgz" -C "$tmp"
mv "$tmp/redis-$V" "$T/redis"
pip download --no-deps "redis==$PY" -d "$tmp" >/dev/null
mkdir -p "$T/redis-py"
python3 -m zipfile -e "$tmp"/redis-"$PY"-*.whl "$T/redis-py"
rm -rf "$tmp"
echo "redis $V, redis-py $PY" > "$T/VERSION"
echo "extracted into $T"
