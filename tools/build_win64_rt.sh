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
compile_one() {
    local src=$1
    local name obj
    name=$(basename "$src" .c)
    obj="$OBJ_DIR/$name.o"
    if [ -f "$obj" ] && [ "$obj" -nt "$src" ]; then return 0; fi
    "$CC" -O2 -I"$SRC_DIR" -c "$src" -o "$obj"
}
export -f compile_one
export CC SRC_DIR OBJ_DIR
find "$SRC_DIR" -maxdepth 1 -name '*.c' ! -name 'rt_os.c' -print0 | xargs -0 -P "$JOBS" -I{} bash -c 'compile_one "$@"' _ {}
objs=()
for f in "$SRC_DIR"/*.c; do
    case "$(basename "$f")" in rt_os.c) continue;; esac
    objs+=("$OBJ_DIR/$(basename "$f" .c).o")
done
rm -f "$OUT"
"$AR" rcs "$OUT" "${objs[@]}"
