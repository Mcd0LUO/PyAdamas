#!/bin/bash
# tsan_build.sh -- build the runtime + a single test program with TSan.
#
# Purpose: data race detection in M>1 concurrent mode (no GIL; ASan only finds memory
# errors, not races). Generated code itself has no TSan instrumentation (hand-written asm),
# but all runtime C is instrumented, so cross-M races on runtime state (VT lifecycle/RC/GC
# accounting) are visible.
#
# Usage: bash tools/tsan_build.sh <test.py> <out-bin> [build-dir]
#       TSAN_OPTIONS='halt_on_error=0' <out-bin>
set -u
SRC=$1; OUT=$2; BUILD=${3:-build/lead}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BIN=$ROOT/$BUILD/pyadamas
TMP=${TMPDIR:-/tmp}/pyadamas_tsan.$$
mkdir -p "$TMP/obj"
trap 'rm -rf "$TMP"' EXIT
PARTS=$(sed -n 's/^set(PYADAMAS_RT_PARTS //p' "$ROOT/CMakeLists.txt" | sed 's/)$//')
[ -n "$PARTS" ] || { echo "错误: 无法从 CMakeLists.txt 解析运行期分区" >&2; exit 1; }
fail=0
for p in $PARTS; do
  gcc -fsanitize=thread -O1 -g -fno-omit-frame-pointer -ffunction-sections -fdata-sections \
      -I "$ROOT/runtime" -c "$ROOT/runtime/rt_$p.c" -o "$TMP/obj/rt_$p.o" 2>"$TMP/err_$p.log" || { echo "编译失败: rt_$p.c" >&2; fail=1; }
done
[ $fail = 0 ] || exit 1
ld -r -o "$TMP/rt_tsan.o" "$TMP"/obj/rt_*.o || exit 1
"$BIN" build -c -O1 -o "$TMP/prog.o" "$SRC" || exit 1
gcc -fsanitize=thread -o "$OUT" "$TMP/prog.o" "$TMP/rt_tsan.o" -lm -ldl -lpthread || exit 1
echo "TSan 构建完成: $OUT"
echo "运行示例: TSAN_OPTIONS='halt_on_error=0' PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_M=8 $OUT"
