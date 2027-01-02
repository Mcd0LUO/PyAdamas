#!/usr/bin/env bash
# tools/build_win64_rt.sh -- parallel MinGW/Clang build of the full Win64 runtime static library.
# Kept for standalone callers; CMake cross-builds object rules directly with depfiles.
# Env overrides: CC / SRC_DIR / OBJ_DIR / OUT / AR / JOBS / LAUNCHER / WIN64_SEED_RT.
# When LAUNCHER is non-empty, wrap each cross-compile with it (CMake passes the repo's
# tools/ccache_wrapper.sh when PYADAMAS_USE_CCACHE=ON); empty compiles directly.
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
# Reuse MinGW's expensive Windows headers, not prebuilt objects. Only force
# the prefix where the source already includes it as its first directive.
PCH="$OBJ_DIR/runtime-prefix.h"
want_pch='#include "rt_internal.h"'
if [ ! -f "$PCH" ] || [ "$(<"$PCH")" != "$want_pch" ]; then
    printf '%s\n' "$want_pch" > "$PCH"
fi
export PCH
compile_pch() {
    run_cc -std=c11 -O2 -ffp-contract=off -I"$SRC_DIR" -I"$SRC_DIR/win_shim" \
        -MMD -MF "$PCH.gch.d" -MQ "$PCH.gch" -x c-header -o "$PCH.gch" "$PCH"
}
# Return 0 when target is missing or any recorded prerequisite is newer.
is_stale() {
    local target=$1 depfile=$2
    python3 - "$target" "$depfile" "$BUILD_SCRIPT" "$OBJ_DIR/compiler.key" <<'PY'
import os, shlex, sys
target, depfile, script, key = sys.argv[1:5]
if not (os.path.isfile(target) and os.path.isfile(depfile)):
    sys.exit(0)
t = os.path.getmtime(target)
if any(os.path.exists(p) and os.path.getmtime(p) > t for p in (script, key)):
    sys.exit(0)
text = open(depfile, encoding="utf-8", errors="replace").read().replace("\\\n", " ")
_, sep, deps = text.partition(":")
if not sep:
    sys.exit(0)
for dep in shlex.split(deps):
    if os.path.exists(dep) and os.path.getmtime(dep) > t:
        sys.exit(0)
sys.exit(1)
PY
}
if is_stale "$PCH.gch" "$PCH.gch.d"; then
    compile_pch
fi
compile_one() {
    local src=$1
    local name obj
    name=$(basename "$src" .c)
    obj="$OBJ_DIR/$name.o"
    if ! is_stale "$obj" "$obj.d"; then return 0; fi
    local line prefix=()
    while IFS= read -r line; do
        if [[ $line == *'#'* ]]; then
            if [[ $line == '#include "rt_internal.h"' ]]; then prefix=(-include "$PCH"); fi
            break
        fi
    done < "$src"
    run_cc -std=c11 -O2 -ffp-contract=off -I"$SRC_DIR" -I"$SRC_DIR/win_shim" \
        "${prefix[@]}" -MMD -MF "$obj.d" -MQ "$obj" -c "$src" -o "$obj"
}
export -f compile_one run_cc is_stale
# Archive only the declared current source list so stale objects cannot leak in.
sources=()
while IFS= read -r -d '' src; do sources+=("$src"); done < <(
    printf '%s\0' "$SRC_DIR"/*.c "$SRC_DIR/win_shim/win_shim.c" | LC_ALL=C sort -z)
objs=()
for src in "${sources[@]}"; do objs+=("$OBJ_DIR/$(basename "$src" .c).o"); done
export CC LAUNCHER SRC_DIR OBJ_DIR AR OUT
printf '%s\0' "${sources[@]}" |
    xargs -0 -r -P "$JOBS" -n1 bash -c 'compile_one "$1"' _
rm -f "$OUT"
"$AR" rcsD "$OUT" "${objs[@]}"
