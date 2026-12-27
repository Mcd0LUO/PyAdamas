#!/usr/bin/env bash
# Concurrent module-cache regression: two processes --rebuild compile hashlib/hmac at once;
# cache writes must be atomic, never reading a truncated mod.s/mod.o/manifest.
set -u
BUILD=${1:?build dir}
PY=${2:?pyadamas binary}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1

for i in $(seq 1 5); do
    "$PY" build --rebuild tests/run/stdlib_hashlib_digests.py -o "$BUILD/cache_race_h$i" \
        >"$BUILD/cache_race_h$i.log" 2>&1 &
    p1=$!
    "$PY" build --rebuild tests/run/stdlib_hmac_vectors.py -o "$BUILD/cache_race_m$i" \
        >"$BUILD/cache_race_m$i.log" 2>&1 &
    p2=$!
    if ! wait "$p1"; then
        echo "hashlib build failed on round $i"
        sed -n '1,8p' "$BUILD/cache_race_h$i.log"
        exit 1
    fi
    if ! wait "$p2"; then
        echo "hmac build failed on round $i"
        sed -n '1,8p' "$BUILD/cache_race_m$i.log"
        exit 1
    fi
done
echo "cache race ok"

