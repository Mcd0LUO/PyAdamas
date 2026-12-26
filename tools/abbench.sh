#!/usr/bin/env bash
# abbench.sh - A/B performance comparison: current workspace vs a git revision.
#
# Why: the core loop of optimization is "change one thing -> measure the gain", which used to require
# manually creating a worktree, writing a timing script, and computing medians. Repeated pitfalls:
#   1. forgetting --rebuild so modcache returned stale artifacts and measured identical binaries;
#   2. measuring once and being misled by system noise (a layout shift was once read as a 17% regression);
#   3. measuring all of A then all of B, folding system drift into the difference.
#
# This script fixes three things:
#   - build the baseline in a separate worktree, never touching the current build directory;
#   - measure alternately (A,B,A,B...) to cancel system drift;
#   - report the median rather than the minimum, with p25/median quantiles.
#
# Usage:
#   tools/abbench.sh                    # current vs HEAD
#   tools/abbench.sh 575d4eb            # current vs a given commit
#   tools/abbench.sh HEAD realistic     # only bench/realistic
#   tools/abbench.sh HEAD all 11        # all benchmarks, 11 rounds
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1

BASE_REF=${1:-HEAD}
SUITE=${2:-all}
REPS=${3:-9}
# Each measurement runs BURST times and averages: a single short run (<100ms) lands at a random
# phase of periodic machine interference with +-20% variance; a burst spans the full period and
# brings variance down to +-1-2%.
BURST=${BURST:-5}
CUR_BIN=${PYADAMAS_BIN:-$ROOT/build/release/pyadamas}

if [ ! -x "$CUR_BIN" ]; then
    echo "error: 当前编译器不存在: $CUR_BIN（先 cmake --build build/release）" >&2
    exit 1
fi

# Pin to the first CPU allowed by the cpuset: CPU 0 is not always in the allowed set in containers.
# Hard-coding taskset -c 0 once failed outright in a cpuset 24-47,72-95 container, and all six cases
# reported ~12.5ms of "failure overhead" that nearly passed as real performance.
PIN_CPU=$(awk '/Cpus_allowed_list/ {print $2}' /proc/self/status | tr ',' '\n' | head -1 | cut -d- -f1)
PIN_CPU=${PIN_CPU:-0}
if ! taskset -c "$PIN_CPU" true 2>/dev/null; then
    echo "error: taskset -c $PIN_CPU 不可用（cpuset 限制？）" >&2
    exit 1
fi

# 1) Baseline: separate worktree + separate build directory.
WT=/tmp/pyadamas-ab-base
rm -rf "$WT"
echo "[1/4] 构建基线 $BASE_REF ..."
git worktree remove --force "$WT" 2>/dev/null
git worktree add --detach "$WT" "$BASE_REF" >/dev/null 2>&1 || {
    echo "error: 无法创建 worktree（$BASE_REF 存在吗？）" >&2; exit 1; }
cmake -S "$WT" -B "$WT/build" -G Ninja -DCMAKE_BUILD_TYPE=Release >/dev/null 2>&1 || {
    echo "error: 基线 configure 失败" >&2; exit 1; }
cmake --build "$WT/build" -j"$(nproc)" >/dev/null 2>&1 || {
    echo "error: 基线构建失败" >&2; exit 1; }
BASE_BIN=$WT/build/pyadamas

# 2) Collect cases.
case "$SUITE" in
    realistic) CASES=$(ls bench/realistic/*.py) ;;
    classic)   CASES=$(ls bench/compare/*.py) ;;
    all)       CASES=$(ls bench/realistic/*.py bench/compare/*.py) ;;
    *)         CASES=$SUITE ;;
esac

OUT=$(mktemp -d)
trap 'rm -rf "$OUT"; git worktree remove --force "$WT" 2>/dev/null' EXIT

# 3) Build both binaries. --rebuild is mandatory: the modcache key does not include the compiler
#    version, so a new compiler with unchanged source hits stale artifacts and yields identical binaries.
echo "[2/4] 编译用例 ..."
declare -A A_BIN B_BIN
for f in $CASES; do
    name=$(basename "$f" .py)
    "$BASE_BIN" build -O2 --rebuild "$f" -o "$OUT/a_$name" >/dev/null 2>&1 || {
        echo "  skip $name（基线编译失败）"; continue; }
    "$CUR_BIN" build -O2 --rebuild "$f" -o "$OUT/b_$name" >/dev/null 2>&1 || {
        echo "  skip $name（当前编译失败）"; continue; }
    A_BIN[$name]=$OUT/a_$name
    B_BIN[$name]=$OUT/b_$name
done

# 4) Alternate measurements. Each round runs A then B, averaging system drift across both sides.
echo "[3/4] 测量 $REPS 轮（交替）..."
for name in "${!A_BIN[@]}"; do
    : > "$OUT/ta_$name"
    : > "$OUT/tb_$name"
done
# Shuffle case order each round and swap A/B order on odd/even rounds. Short cases (<100ms) lock onto
# a fixed phase of periodic machine interference: the same binary once measured +-20% fake difference
# between sides (fannkuch +19.7% / fib -14.6%), which fixed-order alternation cannot cancel. Shuffling
# randomizes the phase.
mapfile -t ALL_NAMES < <(printf '%s\n' "${!A_BIN[@]}")
for rep in $(seq 1 "$REPS"); do
    mapfile -t order < <(printf '%s\n' "${ALL_NAMES[@]}" | sort -R)
    for name in "${order[@]}"; do
        for side in $( (( rep % 2 )) && echo "a b" || echo "b a"); do
            if [ "$side" = a ]; then bin=${A_BIN[$name]}; tf=$OUT/ta_$name
            else bin=${B_BIN[$name]}; tf=$OUT/tb_$name; fi
            s=$(date +%s%N)
            for ((k = 0; k < BURST; k++)); do
                taskset -c "$PIN_CPU" "$bin" >/dev/null 2>&1
            done
            e=$(date +%s%N)
            echo $(( (e - s) / 1000 / BURST )) >> "$tf"
        done
    done
done

# 5) Report table: median + p25 in ms.
echo "[4/4] 结果（中位数，交替 $REPS 轮，taskset -c $PIN_CPU）"
echo ""
printf '%-22s %10s %10s %9s %9s\n' "用例" "基线" "当前" "变化" "p25变化"
printf '%-22s %10s %10s %9s %9s\n' "----" "----" "----" "----" "-------"
tot_a=0; tot_b=0
for name in $(printf '%s\n' "${!A_BIN[@]}" | sort); do
    read -r amed ap25 < <(sort -n "$OUT/ta_$name" | awk '{a[NR]=$1} END{print a[int((NR+1)/2)], a[int((NR+1)/4)]}')
    read -r bmed bp25 < <(sort -n "$OUT/tb_$name" | awk '{a[NR]=$1} END{print a[int((NR+1)/2)], a[int((NR+1)/4)]}')
    [ -z "$amed" ] && continue
    tot_a=$((tot_a + amed)); tot_b=$((tot_b + bmed))
    pct=$(awk -v a="$amed" -v b="$bmed" 'BEGIN{printf "%+.1f%%", (b-a)*100/a}')
    p25=$(awk -v a="$ap25" -v b="$bp25" 'BEGIN{printf "%+.1f%%", (b-a)*100/a}')
    printf '%-22s %9.2fms %9.2fms %9s %9s\n' "$name" \
        "$(awk -v v="$amed" 'BEGIN{print v/1000}')" \
        "$(awk -v v="$bmed" 'BEGIN{print v/1000}')" "$pct" "$p25"
done
echo ""
awk -v a="$tot_a" -v b="$tot_b" 'BEGIN{printf "总计: %.2fms -> %.2fms  %+.1f%%\n", a/1000, b/1000, (b-a)*100/a}'
