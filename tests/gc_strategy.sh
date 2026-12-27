#!/bin/bash
# 0.876: GC strategy switches (PYADAMAS_GC_STRATEGY / PYADAMAS_GC_THRESHOLD_MB) compose correctly.
# Covers rc / rc+gen / rc+gen+incr / rc+gen+incr+thread / off / unknown values, plus the stats header.
set -u
BUILD=$1
BIN=$2
ROOT=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/w.py" <<'EOF'
# 分配 + 显式环：环只在「分代/增量」策略下被回收；纯 RC 策略允许泄漏但结果必须正确。
xs: list = []
xs.append(xs)
for i in range(2000):
    xs.append(str(i))
print(len(xs))
EOF
"$BIN" build -O2 -o "$tmp/w" "$tmp/w.py" || { echo "FAIL compile"; exit 1; }
expect=2001
fail=0
for strat in rc rc+gen rc+gen+incr rc+gen+incr+thread off bogus; do
    out=$(PYADAMAS_GC_STRATEGY=$strat "$tmp/w" 2>"$tmp/err")
    if [ "$out" != "$expect" ]; then
        echo "FAIL strategy=$strat out=$out"
        fail=1
    else
        echo "ok strategy=$strat"
    fi
done
out=$(PYADAMAS_GC_THRESHOLD_MB=1 "$tmp/w" 2>/dev/null)
[ "$out" = "$expect" ] && echo "ok threshold_mb=1" || { echo "FAIL threshold_mb=1 out=$out"; fail=1; }
PYADAMAS_GC_STATS=1 PYADAMAS_GC_STRATEGY=rc+gen+incr "$tmp/w" >/dev/null 2>"$tmp/err"
if grep -q 'strategy=rc+gen+incr' "$tmp/err"; then
    echo "ok stats header"
else
    echo "FAIL stats header"
    head -3 "$tmp/err"
    fail=1
fi

# A promoted self-cycle holds an object outside the cycle. After major collects the cycle, del b drops the last reference.
# The two runs cover a small set and a slice sweep above GC_INCR_MIN_SET.
cat > "$tmp/edge.py" <<'EOF'
import sys

class Box:
    def __del__(self) -> None:
        print("drop")

class Link:
    def __init__(self, b: Box) -> None:
        self.b = b
        self.peer: Link | None = None

def churn(n: int) -> None:
    for j in range(n):
        a = ["x"]

live: list[list[str]] = []
if len(sys.argv) > 1:
    for i in range(25000):
        live.append(["abc", "xyz"])
b = Box()
x = Link(b)
x.peer = x
churn(60000)
del x
churn(350000)
print(1)
del b
print(2, len(live))
EOF
"$BIN" build --rebuild -O2 -o "$tmp/edge" "$tmp/edge.py" || exit 1
for strat in rc+gen rc+gen+incr; do
    for size in 0 25000; do
        args=()
        if [ "$size" != 0 ]; then args+=(large); fi
        expected=$(printf '1\ndrop\n2 %s' "$size")
        for diag in plain stats; do
            flags=()
            if [ "$diag" = stats ]; then flags+=(PYADAMAS_GC_STATS=1 PYADAMAS_RC_STATS=1); fi
            if ! out=$(env PYADAMAS_GC_STRATEGY="$strat" "${flags[@]}" "$tmp/edge" "${args[@]}" 2>"$tmp/err") ||
               [ "$out" != "$expected" ]; then
                echo "FAIL major edge $strat $size $diag: $out"
                cat "$tmp/err"
                exit 1
            fi
        done
        # Entry stats must equal the completed cycles; timing values are not asserted.
        if ! awk '
            $1 == "[rc]" { for (i=1;i<=NF;i++) if ($i ~ /^gc_major=/) { split($i,a,"="); entered=a[2] } }
            $1 == "[gcstats]" && $3 == "major" { done++ }
            $1 == "[gcstats]" && $2 ~ /^strategy=/ { for (i=1;i<=NF;i++) if ($i ~ /^major=/) { split($i,a,"="); reported=a[2] } }
            END { exit !(done > 0 && done == entered && done == reported) }
        ' "$tmp/err"; then
            echo "FAIL major accounting $strat $size"
            cat "$tmp/err"
            exit 1
        fi
        echo "ok major edge and accounting $strat $size"
    done
done
exit $fail
