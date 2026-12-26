#!/usr/bin/env bash
# mn_stress_loop.sh -- repeatedly run the M:N stress case to count intermittent failures (recorded: ~5% at M=8).
# Usage: bash tools/mn_stress_loop.sh [count] [M]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BIN=${PYADAMAS_BIN:-$ROOT/build/lead/pyadamas}
N=${1:-20}
M=${2:-8}
OUT=${OUT:-/tmp/mn_stress_loop}
mkdir -p "$OUT"
"$BIN" build -O2 --rebuild -o "$OUT/mn_stress" "$ROOT/tests/run/mn_stress.py" >/dev/null 2>&1 || { echo "build failed"; exit 1; }
fails=0
for i in $(seq 1 "$N"); do
    if ! PYADAMAS_VT_M=$M timeout 30 "$OUT/mn_stress" > "$OUT/run$i.out" 2>&1; then
        rc=$?
        fails=$((fails+1))
        cp "$OUT/run$i.out" "$OUT/fail$i.out" 2>/dev/null
        echo "run$i FAIL rc=$rc"
    fi
done
echo "M=$M runs=$N fails=$fails"
exit $([ "$fails" -eq 0 ] && echo 0 || echo 1)
