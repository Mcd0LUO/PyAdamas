#!/bin/bash
# tsan_build.sh —— 用 TSan 构建运行期 + 单个测试程序（0.897）。
#
# 用途：NO_GIL 多 M 模式的数据竞争检测（ASan 只查内存错误，不查竞争）。
# 生成代码本身没有 TSan 插桩（手写 asm），但运行期 C 全部插桩，跨 M 竞争运行期
# 状态（VT 生命周期/RC/GC 记账）可以看到。
#
# 用法: bash tools/tsan_build.sh <test.py> <out-bin> [build-dir]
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
echo "运行示例: TSAN_OPTIONS='halt_on_error=0' PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_NO_GIL=1 PYADAMAS_VT_M=8 $OUT"
