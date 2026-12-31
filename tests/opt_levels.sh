#!/usr/bin/env bash
# Optimization level regression: the same cases are compiled and run at -O0 / -O2 / -O3 and compared.
# Usage: opt_levels.sh <build-dir> <pyadamas>
set -u

BUILD=${1:?build dir}
PYADAMAS=${2:?pyadamas binary}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1

FILES=(
    tests/run/list_tuple_unpack.py
    tests/run/comprehension_forms_scope.py
    tests/run/bounds_elim_append_visible.py
    tests/run/opt_semantics_uninit_local.py
    tests/run/simd_reduce_builtins.py
    tests/run/float_sum_order.py
    tests/run/branch_compare_mnemonics.py
    tests/run/inline_small_functions.py
    tests/run/licm_invariant_loops.py
    tests/run/bounds_versioning_row.py
    tests/run/range_len_bounds.py
    # 3.12: empty-container truthiness (a NULL data pointer must not be dereferenced as an array)
    tests/run/empty_container_truth.py
    # Narrowing false-positive classes (walrus / isinstance): must hold at -O0 too
    tests/run/narrow_walrus_isinstance.py
    # R12: assignment-aware None narrowing (is None branch assignment / or-None stripping), same output across -O0..-O3
    tests/run/narrow_none_reassign.py
    # 0.846/0.847: -O3 enables borrow_opt / str_iadd by default; must match the lower tiers
    tests/run/str_iadd_accum.py
)

fail=0
for lvl in 0 2 3; do
    for f in "${FILES[@]}"; do
        name=$(basename "$f" .py)
        printf '  O%s %-32s ' "$lvl" "$name"
        prog="$BUILD/opt_${lvl}_${name}.prog"
        out="$BUILD/opt_${lvl}_${name}.out"
        exp="$BUILD/opt_${lvl}_${name}.exp"
        if ! "$PYADAMAS" build "-O$lvl" -o "$prog" "$f" > "$out" 2>&1; then
            printf 'FAILED\n'
            sed -n '1,6p' "$out"
            fail=1
            continue
        fi
        if ! "$prog" > "$out" 2>&1; then
            printf 'FAILED\n'
            sed -n '1,6p' "$out"
            fail=1
            continue
        fi
        sed -n '/^# --- expect ---$/,$p' "$f" | tail -n +2 | sed -E 's/^# ?//' > "$exp"
        if diff -q "$exp" "$out" > /dev/null 2>&1; then
            printf 'ok\n'
        else
            printf 'OUTPUT DIFF\n'
            diff "$exp" "$out" | head -12
            fail=1
        fi
    done
done

# SIMD float reduction is explicit --fast-math; verify consistency on exactly representable data.
f=tests/run/simd_reduce_builtins.py
name=$(basename "$f" .py)
printf '  O2 --fast-math %-26s ' "$name"
prog="$BUILD/opt_fm_${name}.prog"
out="$BUILD/opt_fm_${name}.out"
exp="$BUILD/opt_fm_${name}.exp"
if "$PYADAMAS" build -O2 --fast-math -o "$prog" "$f" > "$out" 2>&1; then
    if ! "$prog" > "$out" 2>&1; then
        printf 'FAILED\n'
        sed -n '1,6p' "$out"
        fail=1
    else
        sed -n '/^# --- expect ---$/,$p' "$f" | tail -n +2 | sed -E 's/^# ?//' > "$exp"
        if diff -q "$exp" "$out" > /dev/null 2>&1; then
            printf 'ok\n'
        else
            printf 'OUTPUT DIFF\n'
            diff "$exp" "$out" | head -12
            fail=1
        fi
    fi
else
    printf 'FAILED\n'
    sed -n '1,6p' "$out"
    fail=1
fi
exit "$fail"
