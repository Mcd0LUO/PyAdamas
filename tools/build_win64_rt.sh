#!/usr/bin/env bash
# tools/build_win64_rt.sh -- parallel mingw build of the full Win64 runtime static library
# Called from a CMake custom command; env overrides supported: CC / SRC_DIR / OBJ_DIR / OUT / AR / JOBS.
# When LAUNCHER is non-empty, wrap each cross-compile with it (CMake passes the repo's
# tools/ccache_wrapper.sh when PYADAMAS_USE_CCACHE=ON, with the same BASE_DIR/COMPILERCHECK
# semantics as the Linux build); empty/unset compiles directly, same behavior as before;
# cache hits only affect wall clock, object bytes are determined by the compiler.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CC=${CC:-x86_64-w64-mingw32-gcc}
LAUNCHER=${LAUNCHER:-}
if [ -n "$LAUNCHER" ] && [ ! -x "$LAUNCHER" ]; then
    echo "build_win64_rt: LAUNCHER 不可执行: $LAUNCHER" >&2
    exit 2
fi
run_cc() {
    local opts=(-mstackrealign)
    if [[ ${WIN64_SEED_RT:-0} == 1 ]]; then
        opts+=(-DPA_MT_TLS=)
    elif [[ ${WIN64_NATIVE_CLANG:-0} == 1 ]]; then
        opts+=(--target=x86_64-w64-windows-gnu -fno-emulated-tls -Wno-ignored-attributes -Wno-unknown-attributes)
    fi
    if [ -n "$LAUNCHER" ]; then "$LAUNCHER" "$CC" "${opts[@]}" "$@"; else "$CC" "${opts[@]}" "$@"; fi
}
SRC_DIR=${SRC_DIR:-$ROOT/runtime}
OBJ_DIR=${OBJ_DIR:-$ROOT/build/lead/win64_rt}
OUT=${OUT:-$ROOT/build/lead/rt_win64_full.a}
AR=${AR:-x86_64-w64-mingw32-ar}
JOBS=${JOBS:-$(nproc 2>/dev/null || echo 8)}
if [ "$JOBS" -gt 16 ]; then JOBS=16; fi
mkdir -p "$OBJ_DIR"
# Older MinGW GCC emits __emutls_v.* instead of the PE TLS symbols used by Win64 codegen.
if [[ ${WIN64_SEED_RT:-0} != 1 ]]; then
    probe=$(printf "__thread int pa_probe; int get(void) {return pa_probe;}\n" | "$CC" -S -x c -o - -)
    if [[ $probe == *emutls* ]]; then
        CC=$(command -v clang) || { echo "Win64 requires native PE TLS: install clang or a native TLS MinGW compiler" >&2; exit 1; }
        WIN64_NATIVE_CLANG=1
    fi
fi
export WIN64_SEED_RT WIN64_NATIVE_CLANG
key="$CC:$($CC -dumpversion):${WIN64_SEED_RT:-0}:${WIN64_NATIVE_CLANG:-0}"
if [[ ! -f $OBJ_DIR/compiler.key || $(<"$OBJ_DIR/compiler.key") != "$key" ]]; then
    printf "%s\n" "$key" > "$OBJ_DIR/compiler.key"
fi
export BUILD_SCRIPT="$ROOT/tools/build_win64_rt.sh"
# Header timestamps: any runtime/*.h newer than an object forces recompilation (comparing
# only .c would let stale objects carry old declarations, e.g. mixing __thread with plain
# globals -> mingw link undefined reference).
NEWEST_H=""
# Reuse MinGW's expensive Windows headers, not prebuilt objects. Only force
# the prefix where the source already includes it as its first directive.
PCH="$OBJ_DIR/runtime-prefix.h"
printf '#include "rt_internal.h"\n' > "$PCH"
run_cc -std=c11 -O2 -ffp-contract=off -I"$SRC_DIR" -I"$SRC_DIR/win_shim" -x c-header -o "$PCH.gch" "$PCH"
export PCH
compile_one() {
    local src=$1
    local name obj
    name=$(basename "$src" .c)
    obj="$OBJ_DIR/$name.o"
    if [ -f "$obj" ] && [ "$obj" -nt "$src" ] && [ "$obj" -nt "$OBJ_DIR/compiler.key" ] &&
       [ "$obj" -nt "$BUILD_SCRIPT" ] && { [ -z "$NEWEST_H" ] || [ "$obj" -nt "$NEWEST_H" ]; }; then return 0; fi
    local line prefix=()
    while IFS= read -r line; do
        if [[ $line == *'#'* ]]; then
            if [[ $line == '#include "rt_internal.h"' ]]; then prefix=(-include "$PCH"); fi
            break
        fi
    done < "$src"
    run_cc -std=c11 -O2 -ffp-contract=off -I"$SRC_DIR" -I"$SRC_DIR/win_shim" "${prefix[@]}" -c "$src" -o "$obj"
}
NEWEST_H=$(find "$SRC_DIR" "$SRC_DIR/win_shim" -name "*.h" -printf "%T@ %p\n" 2>/dev/null | sort -rn | head -1 | cut -d" " -f2-)
export -f compile_one run_cc
export CC LAUNCHER SRC_DIR OBJ_DIR NEWEST_H
# Start expensive translation units and the compatibility shim in the same pool.
printf '%s\0' "$SRC_DIR"/*.c "$SRC_DIR/win_shim/win_shim.c" |
    xargs -0 -P "$JOBS" -n1 bash -c 'compile_one "$1"' _
objs=("$OBJ_DIR"/*.o)
rm -f "$OUT"
"$AR" rcs "$OUT" "${objs[@]}"
