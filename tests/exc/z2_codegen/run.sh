#!/bin/bash
# tests/exc/z2_codegen/run.sh -- zero-cost exception codegen checks.
#
# Usage: bash tests/exc/z2_codegen/run.sh [build-dir] [pyadamas]
#   Defaults: build/native and <build-dir>/pyadamas.
#
# For every cases/*.py the harness:
#   1) emits assembly with `asm -O0` and checks the exception table shape:
#      at least one .cfi_personality / .cfi_lsda / .gcc_except_table section and
#      the GCC catch-all LSDA header bytes ff 9b;
#   2) checks that pure zero-cost shapes contain no `call _setjmp` and no
#      `call pa_handler_push` (shapes that stay on setjmp are allowed to mix);
#   3) builds and runs the case, comparing stdout byte-for-byte with the
#      `# --- expect ---` block;
#   4) when readelf is available, checks that the executable has a
#      .gcc_except_table section and a zPLR .eh_frame CIE.
#
# Exit code: 0 = all pass; 1 = at least one failure.
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
BUILD=${1:-$ROOT/build/native}
PY=${2:-$BUILD/pyadamas}
if [ ! -x "$PY" ]; then
    echo "pyadamas binary missing or not executable: $PY"
    exit 1
fi

TMP=$(mktemp -d) || { echo "mktemp failed"; exit 1; }
trap 'rm -rf "$TMP"' EXIT

FAILS=0
CHECKS=0
ok()  { CHECKS=$((CHECKS + 1)); printf '[PASS] %s\n' "$*"; }
bad() { CHECKS=$((CHECKS + 1)); FAILS=$((FAILS + 1)); printf '[FAIL] %s\n' "$*"; }

echo "==== z2_codegen (exception table shape and behavior) ===="
echo "repo root: $ROOT"
echo "pyadamas:  $PY"
echo

for f in "$HERE"/cases/*.py; do
    name=$(basename "$f" .py)
    echo "-- $name"
    s="$TMP/$name.s"

    if ! "$PY" asm -O0 "$f" > "$s" 2> "$TMP/$name.asm.err"; then
        bad "$name: asm failed"
        sed -n '1,5p' "$TMP/$name.asm.err"
        continue
    fi

    sj=$(grep -c 'call _setjmp' "$s" || true)
    push=$(grep -c 'call pa_handler_push' "$s" || true)
    pers=$(grep -c '\.cfi_personality' "$s" || true)
    lsda=$(grep -c '\.cfi_lsda' "$s" || true)
    table=$(grep -c '\.section \.gcc_except_table' "$s" || true)
    ff=$(grep -c '\.byte 0xff' "$s" || true)
    b9=$(grep -c '\.byte 0x9b' "$s" || true)

    if [ "$pers" -ge 1 ] && [ "$lsda" -ge 1 ] && [ "$table" -ge 1 ]; then
        ok "$name: emits .cfi_personality / .cfi_lsda / .gcc_except_table (tables=$table)"
    else
        bad "$name: incomplete LSDA emission (personality=$pers lsda=$lsda table=$table)"
    fi
    if [ "$ff" -ge 1 ] && [ "$b9" -ge 1 ]; then
        ok "$name: LSDA header is ff 9b (GCC catch-all form)"
    else
        bad "$name: LSDA header is not ff 9b"
    fi
    if [ "$sj" -eq 0 ]; then
        if [ "$push" -eq 0 ]; then
            ok "$name: pure zero-cost shape has no _setjmp / pa_handler_push"
        else
            bad "$name: zero setjmp but $push pa_handler_push calls"
        fi
    else
        ok "$name: mixed shape (setjmp fallback for $sj try region(s))"
    fi

    prog="$TMP/$name.prog"
    out="$TMP/$name.out"
    if ! "$PY" build -O0 -o "$prog" "$f" > "$TMP/$name.build.log" 2>&1; then
        bad "$name: build failed"
        sed -n '1,5p' "$TMP/$name.build.log"
        continue
    fi
    "$prog" > "$out" 2> "$TMP/$name.run.err"
    rc=$?
    if [ "$rc" -eq 0 ]; then
        ok "$name: program exited 0"
    else
        bad "$name: program exited $rc"
    fi
    sed -n '/^# --- expect ---$/,$p' "$f" | tail -n +2 | sed -E 's/^# ?//' > "$TMP/$name.exp"
    if cmp -s "$TMP/$name.exp" "$out"; then
        ok "$name: stdout matches expect block"
    else
        bad "$name: stdout differs from expect block"
        diff "$TMP/$name.exp" "$out" | head -12
    fi

    if command -v readelf >/dev/null 2>&1; then
        if readelf -S "$prog" 2>/dev/null | grep -q '\.gcc_except_table'; then
            ok "$name: executable has .gcc_except_table"
        else
            bad "$name: executable has no .gcc_except_table"
        fi
        if readelf -wf "$prog" 2>/dev/null | grep -q 'zPLR'; then
            ok "$name: .eh_frame CIE has zPLR"
        else
            bad "$name: .eh_frame CIE has no zPLR"
        fi
    fi
    echo
done

echo "==== result: $((CHECKS - FAILS))/$CHECKS PASS ===="
if [ "$FAILS" -ne 0 ]; then
    echo "FAIL"
    exit 1
fi
echo "PASS"
exit 0
