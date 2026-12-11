#!/usr/bin/env bash
# tools/build_win64_rt.sh -- mingw 并行构建 Win64 全运行期静态库（0.742）
# 由 CMake 自定义命令调用；也支持环境变量覆盖：CC / SRC_DIR / OBJ_DIR / OUT / AR / JOBS。
# R38b：LAUNCHER 非空时每次交叉编译前套一层（CMake 在 PYADAMAS_USE_CCACHE=ON 时传
# 入仓库自带的 tools/ccache_wrapper.sh，与 Linux 构建同一套 BASE_DIR/COMPILERCHECK 语义）；
# 为空/未设置则直编，行为与 R37 前一致；缓存命中只影响墙钟，对象字节由编译器决定。
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CC=${CC:-x86_64-w64-mingw32-gcc}
LAUNCHER=${LAUNCHER:-}
if [ -n "$LAUNCHER" ] && [ ! -x "$LAUNCHER" ]; then
    echo "build_win64_rt: LAUNCHER 不可执行: $LAUNCHER" >&2
    exit 2
fi
run_cc() {
    if [ -n "$LAUNCHER" ]; then "$LAUNCHER" "$CC" "$@"; else "$CC" "$@"; fi
}
SRC_DIR=${SRC_DIR:-$ROOT/runtime}
OBJ_DIR=${OBJ_DIR:-$ROOT/build/lead/win64_rt}
OUT=${OUT:-$ROOT/build/lead/rt_win64_full.a}
AR=${AR:-x86_64-w64-mingw32-ar}
JOBS=${JOBS:-$(nproc 2>/dev/null || echo 8)}
if [ "$JOBS" -gt 8 ]; then JOBS=8; fi
mkdir -p "$OBJ_DIR"
# 头文件时间戳：任何 runtime/*.h 比对象新都要重编（0.852：只比 .c 会让陈旧对象带上旧声明，
# 例如 __thread 与普通全局混用 → mingw 链接 undefined reference）。
NEWEST_H=""
compile_one() {
    local src=$1
    local name obj
    name=$(basename "$src" .c)
    obj="$OBJ_DIR/$name.o"
    if [ -f "$obj" ] && [ "$obj" -nt "$src" ] && { [ -z "$NEWEST_H" ] || [ "$obj" -nt "$NEWEST_H" ]; }; then return 0; fi
    run_cc -O2 -I"$SRC_DIR" -I"$SRC_DIR/win_shim" -c "$src" -o "$obj"
}
NEWEST_H=$(find "$SRC_DIR" "$SRC_DIR/win_shim" -name "*.h" -printf "%T@ %p\n" 2>/dev/null | sort -rn | head -1 | cut -d" " -f2-)
export -f compile_one run_cc
export CC LAUNCHER SRC_DIR OBJ_DIR NEWEST_H
find "$SRC_DIR" -maxdepth 1 -name '*.c' -print0 | xargs -0 -P "$JOBS" -I{} bash -c 'compile_one "$@"' _ {}
# POSIX 兼容垫片（lstat/uname/getuid/urandom/opendir）单独编成一个对象。
run_cc -O2 -I"$SRC_DIR" -I"$SRC_DIR/win_shim" -c "$SRC_DIR/win_shim/win_shim.c" -o "$OBJ_DIR/win_shim.o"
objs=("$OBJ_DIR"/*.o)
rm -f "$OUT"
"$AR" rcs "$OUT" "${objs[@]}"
