#!/bin/bash
# Baseline measurement: wall clock of two vthread workloads at M=1/2/4/8.
#
# Purpose: set a baseline for true M:N (CPU parallelism) -- the GIL is now fully removed,
# so M>1 is always concurrent; CPU-bound workloads should scale with M (workloads passing
# only scalars across M); sleep-bound workloads are coordinated by vthread timers and can
# overlap even at M=1.
#
# A third column iso_ms: isolated mode (PYADAMAS_VT_ISOLATE=1) scalar workload -- passing
# only scalars across M, the form that can truly parallelize under per-M isolated heaps.
#
# Usage: bash tools/mn_cpu_scaling.sh [build-dir]   (default build/lead)
set -u
BUILD=${1:-build/lead}
BIN=${PYADAMAS:-$BUILD/pyadamas}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TMP=${TMPDIR:-/tmp}/mn_cpu_scaling.$$
mkdir -p "$TMP"
trap 'rm -rf "$TMP"' EXIT

CPU_SRC=$TMP/cpu.py
cat > "$CPU_SRC" <<'EOF'
def spin(n: int) -> None:
    s = 0
    for i in range(n):
        s += i % 7
    print(s)

h1 = go spin(4000000)
h2 = go spin(4000000)
h3 = go spin(4000000)
h4 = go spin(4000000)
h5 = go spin(4000000)
h6 = go spin(4000000)
h7 = go spin(4000000)
h8 = go spin(4000000)
join(h1)
join(h2)
join(h3)
join(h4)
join(h5)
join(h6)
join(h7)
join(h8)
EOF

SLEEP_SRC=$TMP/sleep.py
cat > "$SLEEP_SRC" <<'EOF'
def nap() -> None:
    sleep(50)

h1 = go nap()
h2 = go nap()
h3 = go nap()
h4 = go nap()
h5 = go nap()
h6 = go nap()
h7 = go nap()
h8 = go nap()
join(h1)
join(h2)
join(h3)
join(h4)
join(h5)
join(h6)
join(h7)
join(h8)
EOF

ISO_SRC=$TMP/iso.py
cat > "$ISO_SRC" <<'EOF'
def spin(n: int) -> None:
    s = 0
    for i in range(n):
        s += i % 7

h1 = go spin(4000000)
h2 = go spin(4000000)
h3 = go spin(4000000)
h4 = go spin(4000000)
h5 = go spin(4000000)
h6 = go spin(4000000)
h7 = go spin(4000000)
h8 = go spin(4000000)
join(h1)
join(h2)
join(h3)
join(h4)
join(h5)
join(h6)
join(h7)
join(h8)
EOF

"$BIN" build -O2 --rebuild "$CPU_SRC" -o "$TMP/cpu" >/dev/null 2>&1 || { echo "build failed: cpu"; exit 1; }
PYADAMAS_VT_ISOLATE=1 "$BIN" build -O2 --rebuild "$ISO_SRC" -o "$TMP/iso" >/dev/null 2>&1 || { echo "build failed: iso"; exit 1; }
"$BIN" build -O2 --rebuild "$SLEEP_SRC" -o "$TMP/sleep" >/dev/null 2>&1 || { echo "build failed: sleep"; exit 1; }

bench() {
    local bin=$1 m=$2 best=999999
    local i t0 t1 ms
    for i in 1 2 3; do
        t0=$(date +%s%N)
        if [ "${3:-}" = "iso" ]; then
            PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_M=$m "$bin" >/dev/null 2>&1
        else
            PYADAMAS_VT_M=$m "$bin" >/dev/null 2>&1
        fi
        t1=$(date +%s%N)
        ms=$(( (t1 - t0) / 1000000 ))
        [ "$ms" -lt "$best" ] && best=$ms
    done
    echo "$best"
}

printf '%-6s %12s %12s %12s\n' M cpu_ms sleep_ms iso_ms
for m in 1 2 4 8; do
    printf '%-6s %12s %12s %12s\n' "$m" "$(bench "$TMP/cpu" $m)" "$(bench "$TMP/sleep" $m)" "$(bench "$TMP/iso" $m iso)"
done
