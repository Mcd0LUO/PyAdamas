#!/usr/bin/env bash
# tools/build_win64_rt.sh -- mingw 并行构建 Win64 全运行期静态库（0.742）
# 由 CMake 自定义命令调用；也支持环境变量覆盖：CC / SRC_DIR / OBJ_DIR / OUT / AR / JOBS。
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CC=${CC:-x86_64-w64-mingw32-gcc}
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
    "$CC" -O2 -I"$SRC_DIR" -I"$SRC_DIR/win_shim" -c "$src" -o "$obj"
}
NEWEST_H=$(find "$SRC_DIR" "$SRC_DIR/win_shim" -name "*.h" -printf "%T@ %p\n" 2>/dev/null | sort -rn | head -1 | cut -d" " -f2-)
export -f compile_one
export CC SRC_DIR OBJ_DIR NEWEST_H
find "$SRC_DIR" -maxdepth 1 -name '*.c' -print0 | xargs -0 -P "$JOBS" -I{} bash -c 'compile_one "$@"' _ {}
# POSIX 兼容垫片（lstat/uname/getuid/urandom/opendir）单独编成一个对象。
"$CC" -O2 -I"$SRC_DIR" -I"$SRC_DIR/win_shim" -c "$SRC_DIR/win_shim/win_shim.c" -o "$OBJ_DIR/win_shim.o"
objs=("$OBJ_DIR"/*.o)
rm -f "$OUT"
"$AR" rcs "$OUT" "${objs[@]}"
