#!/bin/bash
# 0.876：GC 策略开关（PYADAMAS_GC_STRATEGY / PYADAMAS_GC_THRESHOLD_MB）可组合且正确。
# 覆盖 rc / rc+gen / rc+gen+incr / rc+gen+incr+thread / off / 未知值，以及统计头。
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
exit $fail
