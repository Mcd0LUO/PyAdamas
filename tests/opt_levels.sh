#!/usr/bin/env bash
# 优化等级回归：同一批用例分别用 -O0 / -O1 / -O2 / -O3 编译运行并比对输出。
# 用法：opt_levels.sh <build-dir> <pyadamas>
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
    # 3.12：空容器真值判断（data 指针 NULL 也不能被当数组解引用）
    tests/run/empty_container_truth.py
    # 窄化三类假阳性（walrus / isinstance）：-O0 下也要成立
    tests/run/narrow_walrus_isinstance.py
    # R12：赋值感知 None 窄化（is None 分支赋值 / or 去 None），-O0..-O3 输出一致
    tests/run/narrow_none_reassign.py
    # 0.846/0.847：-O3 默认打开 borrow_opt / str_iadd，语义必须与低档一致
    tests/run/str_iadd_accum.py
)

fail=0
for lvl in 0 1 2 3; do
    for f in "${FILES[@]}"; do
        name=$(basename "$f" .py)
        printf '  O%s %-32s ' "$lvl" "$name"
        prog="$BUILD/opt_${lvl}_${name}.prog"
        out="$BUILD/opt_${lvl}_${name}.out"
        exp="$BUILD/opt_${lvl}_${name}.exp"
        if ! "$PYADAMAS" run --rebuild "-O$lvl" -o "$prog" "$f" > "$out" 2>&1; then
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

# SIMD 浮点归约是显式 --fast-math；用精确可表示的数据验证结果一致。
f=tests/run/simd_reduce_builtins.py
name=$(basename "$f" .py)
printf '  O2 --fast-math %-26s ' "$name"
prog="$BUILD/opt_fm_${name}.prog"
out="$BUILD/opt_fm_${name}.out"
exp="$BUILD/opt_fm_${name}.exp"
if "$PYADAMAS" run --rebuild -O2 --fast-math -o "$prog" "$f" > "$out" 2>&1; then
    sed -n '/^# --- expect ---$/,$p' "$f" | tail -n +2 | sed -E 's/^# ?//' > "$exp"
    if diff -q "$exp" "$out" > /dev/null 2>&1; then
        printf 'ok\n'
    else
        printf 'OUTPUT DIFF\n'
        diff "$exp" "$out" | head -12
        fail=1
    fi
else
    printf 'FAILED\n'
    sed -n '1,6p' "$out"
    fail=1
fi
exit "$fail"
