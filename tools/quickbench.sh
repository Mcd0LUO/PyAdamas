#!/bin/bash
# quickbench.sh -- time "best of N runs" for cases in bench/realistic, for single-version regression.
#
#   bash tools/quickbench.sh                       # default queue_sim str_build
#   bash tools/quickbench.sh nbody matmul          # specific cases
#   PYADAMAS_BIN=build/dev/pyadamas REP=9 bash tools/quickbench.sh
#
# The pyadamas binary path is derived from the script location; no edits needed across machines/build dirs.
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
BIN=${PYADAMAS_BIN:-$ROOT/build/release/pyadamas}
OUT=${OUT:-/tmp/pyadamas-quickbench}
REP=${REP:-5}
mkdir -p "$OUT"
CASES="${*:-queue_sim str_build}"

fail=0
for c in $CASES; do
    src=$ROOT/bench/realistic/$c.py
    [ -f "$src" ] || { echo "no such case: $c"; fail=1; continue; }
    if ! "$BIN" build -o "$OUT/$c" "$src" > "$OUT/$c.build" 2>&1; then
        echo "BUILD FAIL $c"; tail -3 "$OUT/$c.build"; fail=1; continue
    fi
done

for c in $CASES; do
    [ -x "$OUT/$c" ] || continue
    "$OUT/$c" > "$OUT/$c.out" 2>&1
    best=999999999
    for _ in $(seq "$REP"); do
        s=$(date +%s%N)
        "$OUT/$c" > /dev/null 2>&1
        e=$(date +%s%N)
        d=$(( (e - s) / 1000000 ))
        [ "$d" -lt "$best" ] && best=$d
    done
    printf "%-14s %6d ms  out=[%s]\n" "$c" "$best" "$(head -c 40 "$OUT/$c.out")"
done
exit $fail
