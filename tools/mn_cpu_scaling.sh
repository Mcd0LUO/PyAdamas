#!/bin/bash
# P2 基线度量（0.850）：M=1/2/4/8 下两类 vthread 工作负载的墙钟。
#
# 目的：给「真 M:N（CPU 并行）」定基线——当前 P1.b 有 GIL，CPU-bound 工作负载
# 应当近似**不随 M 扩展**（这是 P2 要解决的问题）；sleep-bound 负载由 vthread
# 定时器协作，M=1 也能重叠（P1 已经拿到的部分）。
#
# 0.863 加第三列 iso_ms：**隔离模式**（PYADAMAS_VT_ISOLATE=1）的标量负载——跨 M 只传
# 标量，是将来「per-M 隔离堆 + 去 GIL」真正能并行的形态，当前仍受 GIL 限制。
#
# 用法：bash tools/mn_cpu_scaling.sh [build-dir]   （默认 build/lead）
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
        elif [ "${3:-}" = "nogil" ]; then
            # 0.889：隔离 + per-M 堆 + 去 GIL 的 CPU 并行（实验开关）。
            PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_NO_GIL=1 PYADAMAS_VT_M=$m "$bin" >/dev/null 2>&1
        else
            PYADAMAS_VT_M=$m "$bin" >/dev/null 2>&1
        fi
        t1=$(date +%s%N)
        ms=$(( (t1 - t0) / 1000000 ))
        [ "$ms" -lt "$best" ] && best=$ms
    done
    echo "$best"
}

printf '%-6s %12s %12s %12s %12s\n' M cpu_ms sleep_ms iso_ms nogil_ms
for m in 1 2 4 8; do
    printf '%-6s %12s %12s %12s %12s\n' "$m" "$(bench "$TMP/cpu" $m)" "$(bench "$TMP/sleep" $m)" "$(bench "$TMP/iso" $m iso)" "$(bench "$TMP/iso" $m nogil)"
done
