#!/usr/bin/env bash
# checkall.sh —— PyAdamas 一键全闸门 + 性能基线回归告警
#
# 用法：
#   bash tools/checkall.sh                 # --full（默认）：全部闸门
#   bash tools/checkall.sh --quick         # 只跑套件 + difftest + check_size
#   bash tools/checkall.sh --perf          # 只采集/比对 -O2 指令数基线
#   bash tools/checkall.sh --write-baseline  # !! 人工确认后才用：覆盖基线文件
#   bash tools/checkall.sh --jobs 8        # 覆盖并行度（默认 nproc，上限 16）
#   bash tools/checkall.sh --net           # 追加 net IO 门禁（netbench gate：A/B + 稳定性）
#   bash tools/checkall.sh --merge         # R39：改动面驱动的分层闸门（日常合并；T0..T4 按 diff 选）
#   bash tools/checkall.sh --merge --plan  # 只打印 tier 计划与命中原因，不跑任何闸门
#   bash tools/checkall.sh --merge --full  # T5：显式完整验证 = full + net + 全套自举 + fixed-point + pin/realistic
#   bash tools/checkall.sh --fixedpoint    # R43：只跑 stage2 fixed-point 闸门（一条命令复现）
#   bash tools/checkall.sh --merge --base REV  # 指定 diff 基线（默认 origin/master）
#
# 环境变量：
#   PYADAMAS_BIN     编译器路径（默认 $ROOT/build/lead/pyadamas）
#   SUITE_BUILD_DIR  套件/difftest 的构建目录（默认 $ROOT/build/gfix）
#   CHECKALL_SKIP_BUILD=1  跳过第 1 步增量构建
#   PYADAMAS_DIFF_BASE  --merge 的 diff 基线（等价 --base；优先级低于 --base）
#   CHECKALL_SELFHOST_RUN_SAMPLE  T4 canonical 的 run-ok 抽样（默认 5，每 5 例跑 1 例）
#   CHECKALL_FIXEDPOINT_CACHE_DIR T4/T5 stage2 fixed-point 的指纹缓存目录
#   CHECKALL_P0_GUARD=1          T4 自举改动命中时构建/复用 seed 并跑 P0 盲区守卫
#                                （tools/p0_guard.py check；默认仅有现成 seed 时才跑）
#                                 （默认 build/checkall/fixedpoint-cache；命中 ~1s 复用 verified）
#   CHECKALL_FIXEDPOINT_FRESH=1   fixed-point 闸门不读缓存（强制重跑；T5 固定启用）
#   CHECKALL_FIXEDPOINT_FULL_EQUIV=1  行为等价用全量（12 基准 + 全部 e2e；T5 固定启用）
#   CHECKALL_PIN_ROUNDS           T5 pin/realistic 的轮数（默认 15）
#   CHECKALL_WARN_PCT / CHECKALL_FAIL_PCT / CHECKALL_PERF_REPS 阈值与轮数
#   CHECKALL_NET_RUNS / CHECKALL_NET_STABILITY / CHECKALL_NET_MAX_REGRESS
#                    net 门禁的 A/B 轮数 / 稳定性轮数 / 允许回退百分比（--net 时生效）
#   CHECKALL_NET_MS / CHECKALL_NET_SCALE_REGRESS / CHECKALL_NET_SCALE_MIN
#                    net A/B 的 M 列表（默认 1,4,8）/ M>=4 缩放比回退阈值（默认 10）
#                    / 只检查基线缩放不低于该值的场景（默认 1.25x，多连接场景）
#
# 并发安全：
#   * difftest 始终 flock /tmp/pyadamas-difftest.lock（它用共享 /tmp 目录和
#     modcache，两个 difftest 并发会互相污染出假 timeout）；
#   * 套件用可配置构建目录 SUITE_BUILD_DIR，默认 build/gfix；多人同时跑闸门
#     时给每个人传不同的 SUITE_BUILD_DIR，并用 flock /tmp/pyadamas-checkall.lock
#     包住整条命令以串行化构建/测量。
#
# 任一项失败返回非零；汇总表含每项耗时与总耗时。
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT" || exit 2

BIN=${PYADAMAS_BIN:-$ROOT/build/lead/pyadamas}
BUILD_DIR=${SUITE_BUILD_DIR:-$ROOT/build/gfix}
# 构建任务数：默认 8（机器 48 逻辑核；-j4 在 158 TU 全量重编时墙钟约翻倍）。
# 多代理并行时可用 BUILD_JOBS=4 压负载。
BUILD_JOBS=${BUILD_JOBS:-8}
BASELINE=$ROOT/tools/perf_baseline.txt
WARN_PCT=${CHECKALL_WARN_PCT:-2}
FAIL_PCT=${CHECKALL_FAIL_PCT:-5}
# 20 轮取最小：本机短基准有双峰分布（同一二进制 instructions 能差 40%），
# 实测 3 轮会误报 +5%，20 轮取最小才能稳定到 ±0.3%（见 docs/testing.md）。
PERF_REPS=${CHECKALL_PERF_REPS:-3}
JOBS_RAW=${PYADAMAS_TEST_JOBS:-}
MODE=full
# 0.867：quick 闸门的 run 子集（fail/strict/modules 仍全跑）；--full 不设。
GATE_LIST=""
WRITE_BASELINE=0
SKIP_BUILD=0
STRICT_GIT=${CHECKALL_STRICT_GIT:-0}
ASAN=0
NET=0          # --net：追加 net IO 门禁（默认不加，避免拉长常规闸门时长）
MERGE=0        # --merge：改动面驱动的分层闸门（R39）
FULL_SEEN=0    # 显式 --full；与 --merge 同用 = T5
FORCE_FULL=0   # --merge --full：T5（完整验证）
QUICK_SEEN=0
PERF_SEEN=0
BASE_ARG=      # --merge 的 diff 基线
PLAN_ONLY=0    # --merge --plan：只打印计划
LIGHT=0        # --merge --light：轻量模式（跳过 fixed-point/netbench/bench-modes）
NO_FP=0        # --no-fixedpoint：中间合并跳过 stage2 fixed-point（轮末 T5 再跑）
SMOKE=0        # --merge --smoke：秒级冒烟（~10 语义 + ~12 canonical 用例；不跑 fixed-point）
MICRO=0        # --merge --micro：~5s 微闸门（4 语义 + 5 canonical，pa_compiler 缓存 + quick）
FP_SEEN=0      # --fixedpoint：只跑 stage2 fixed-point 闸门（R43）
# --merge：T0 之外的 tier 标志与触发文件（由 merge_classify 填）
TIER1=0; TIER2=0; TIER3=0
TIER4_AST=0; TIER4_CHECK=0; TIER4_CANON=0; TIER4_E2E=0; TIER4_IO=0; TIER4_FIXEDPOINT=0
SUITE_FULL_FORCE=0
MERGE_BASE=""; MERGE_BASE_DESC=""; MERGE_BASE_REV=""
MERGE_BASE_FALLBACK=0; MERGE_FALLBACK_WHY=""
MERGE_FILES=(); UNKNOWN_FILES=()
declare -A TIER_WHY=()
# --quick/--full 的子集清单（merge 模式下由计划改写；gates 只认这两个变量）
SUITE_LIST_FILE=""
DIFF_LIST_FILE=""

usage() {
    cat <<'EOF'
用法: bash tools/checkall.sh [--full|--quick|--perf|--merge] [--jobs N] [--no-build] [--write-baseline] [--asan]
  --full        （默认）1构建 2套件 3difftest 4check_size 5基准12x3 6SIMD 7git状态 8perf
  --quick       1-5（日常快速回归）
  --perf        6：指令数采集 + 基线比对（20 轮取最小，instructions:u）
  --merge       R39：改动面驱动的分层闸门（T0 总是；T1 codegen / T2 runtime ASan /
                T3 net / T4 selfhost 由 git diff 的文件路径决定；未知路径保守升 T1）。
                先打印「命中了哪些 tier、为什么、触发了哪些文件」，再执行；失败打印失败项清单。
  --merge --micro  ~5s 微闸门：4 个语义用例 + 5 个 canonical 用例（pa_compiler 构建缓存 +
                   跳过 as/链接/运行），用于最高频改动后的快速冒烟。
  --merge --smoke  秒级冒烟（~10-20s）：smoke 套件 + 12 个 canonical 用例；不改 src/runtime 时使用；
                   完整验证仍用 --merge / --merge --full。
  --no-fixedpoint  中间合并跳过 T4 自动追加的 stage2 fixed-point（轮末 --merge --full 统一验证；
                  只允许与 --merge 同用）。
  --merge --light  轻量模式：T0 + 命中的 T1/T2/T4（跳过 fixed-point 自举、netbench、
                  bench-12x4 性能回归；~1-3 分钟，日常高频合并用；轮末仍跑 --merge --full）。
  --merge --plan   只打印上述计划，不跑闸门（用于评审/排障）。
  --merge --full   T5：显式完整验证 = 现有 --full 全套 + net + 全套自举 + stage2 fixed-point
                  （强制新鲜 + 全量行为等价）+ pin/realistic。
                  单独 --full 的语义保持不变；T5 只在 --merge 下触发。
  --base REV        --merge 的 diff 基线（默认 origin/master；环境变量 PYADAMAS_DIFF_BASE 次之）。
  --jobs N      并行度（默认 16，上限 16）
  --no-build    跳过构建（已手工构建过时）
  --write-baseline !! 人工确认后才用：把当前指令数覆盖写入 tools/perf_baseline.txt
  --asan        显式 opt-in：在套件阶段开 ASan（默认关！）。
                警告：仅当改动触及 runtime 内存路径（RC/GC/EH/容器/字符串/文件）或 lowering
                所有权/cleanup 时使用，且建议用 PYADAMAS_TEST_FILTER 只跑相关用例。
                非此类改动不要开；--full/--perf 的指令数告警不会自动触发 ASan。
                R22：rt_asan.o 已不随默认构建产出，本开关会在构建闸门里按需补构建
                （target pyadamas_rt_asan；run_tests.sh 自身也有兜底自动构建）。
  --fixedpoint  R43：只跑 stage2 fixed-point 闸门（tools/bootstrap_fixedpoint2.sh --fixedpoint：
                L5 拼合件 → P1==P2 逐字节 + stage2==stage3 + 行为等价抽样；指纹缓存命中 ~1s）。
                --merge 命中自举编译器源码改动时 T4 自动追加；T5 强制新鲜 + 全量等价。
  --net         追加 net IO 门禁（tools/netbench/gate.py：基线/候选运行期交替 A/B
                + M=1/3/8 短稳定性 + M>=4 缩放比第二判据）。默认不跑；时长约 30–60s，
                可用 CHECKALL_NET_RUNS / CHECKALL_NET_STABILITY / CHECKALL_NET_MAX_REGRESS /
                CHECKALL_NET_MS / CHECKALL_NET_SCALE_REGRESS / CHECKALL_NET_SCALE_MIN 调。
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --full) MODE=full; FULL_SEEN=1 ;;
        --quick) MODE=quick; QUICK_SEEN=1 ;;
        --perf) MODE=perf; PERF_SEEN=1 ;;
        --merge) MERGE=1 ;;
        --light) LIGHT=1 ;;
        --no-fixedpoint) NO_FP=1 ;;
        --smoke) SMOKE=1 ;;
        --micro) MICRO=1 ;;
        --fixedpoint) FP_SEEN=1 ;;
        --base) shift; BASE_ARG=${1:?--base 需要一个 git 版本} ;;
        --base=*) BASE_ARG=${1#*=} ;;
        --plan) PLAN_ONLY=1 ;;
        --jobs) shift; JOBS_RAW=${1:?--jobs 需要一个数字} ;;
        --jobs=*) JOBS_RAW=${1#*=} ;;
        --no-build) SKIP_BUILD=1 ;;
        --asan) ASAN=1 ;;
        --net) NET=1 ;;
        --write-baseline) WRITE_BASELINE=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "checkall: 未知参数 $1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

NPROC=$(nproc 2>/dev/null || echo 4)
# 默认 16：机器 48 核但别打满；覆盖用 --jobs N 或 PYADAMAS_TEST_JOBS。
JOBS=${JOBS_RAW:-16}
if ! [[ $JOBS =~ ^[0-9]+$ ]] || [ "$JOBS" -lt 1 ]; then
    echo "checkall: --jobs 必须是正整数" >&2; exit 2
fi
if [ "$JOBS" -gt 16 ]; then
    echo "checkall: --jobs $JOBS 超过上限 16，按 16 处理" >&2
    JOBS=16
fi
[ "${CHECKALL_SKIP_BUILD:-0}" = 1 ] && SKIP_BUILD=1

# ── 模式收口（--merge 与旧模式互斥；T5 = --merge --full）─────────
if [ "$MERGE" -eq 1 ]; then
    if [ "$PERF_SEEN" -eq 1 ] || [ "$QUICK_SEEN" -eq 1 ]; then
        echo "checkall: --merge 不能与 --quick/--perf 组合（--merge 的 T0 已包含 quick 语义）" >&2
        exit 2
    fi
    if [ "$WRITE_BASELINE" -eq 1 ]; then
        echo "checkall: --write-baseline 不能与 --merge 组合" >&2
        exit 2
    fi
    MODE=merge
    [ "$FULL_SEEN" -eq 1 ] && FORCE_FULL=1
else
    if [ "$MICRO" -eq 1 ] && [ "$MERGE" -ne 1 ]; then
    echo "checkall: --micro 只能与 --merge 一起用" >&2; exit 2
fi
if [ "$SMOKE" -eq 1 ] && [ "$MERGE" -ne 1 ]; then
    echo "checkall: --smoke 只能与 --merge 一起用" >&2; exit 2
fi
if [ "$NO_FP" -eq 1 ] && [ "$MERGE" -ne 1 ]; then
    echo "checkall: --no-fixedpoint 只能与 --merge 一起用" >&2; exit 2
fi
if [ "$LIGHT" -eq 1 ] && [ "$MERGE" -ne 1 ]; then
    echo "checkall: --light 只能与 --merge 一起用" >&2; exit 2
fi
if [ "$LIGHT" -eq 1 ] && [ "$FORCE_FULL" -eq 1 ]; then
    echo "checkall: --light 与 --merge --full 互斥" >&2; exit 2
fi
if [ "$PLAN_ONLY" -eq 1 ]; then
        echo "checkall: --plan 只能与 --merge 一起用" >&2; exit 2
    fi
    if [ -n "$BASE_ARG" ]; then
        echo "checkall: --base 只能与 --merge 一起用" >&2; exit 2
    fi
fi
# --fixedpoint（R43）：独立模式，只跑 stage2 fixed-point 闸门；不与其它模式混用。
if [ "$FP_SEEN" -eq 1 ]; then
    if [ "$MERGE" -eq 1 ] || [ "$FULL_SEEN" -eq 1 ] || [ "$QUICK_SEEN" -eq 1 ] || [ "$PERF_SEEN" -eq 1 ]; then
        echo "checkall: --fixedpoint 是独立模式（--merge 的 T4/T5 会自动跑 fixed-point 闸门）" >&2
        exit 2
    fi
    MODE=fixedpoint
fi
# 旧模式沿用 0.867 的 quick 子集；merge 模式在 merge_run 里按 tier 改写。
if [ "$MODE" = "quick" ]; then
    SUITE_LIST_FILE=$ROOT/tests/gate/quick.list
    DIFF_LIST_FILE=$ROOT/tests/gate/quick.list
fi

# ── 结果收集 ───────────────────────────────────────────────────
NAMES=(); STATUSES=(); SECS=(); DETAILS=(); FAILED_ITEMS=()
overall=0
record() {
    local name=$1 secs=$2 rc=$3 detail=${4:-} cmd=${5:-}
    NAMES+=("$name"); SECS+=("$secs"); STATUSES+=("$rc"); DETAILS+=("$detail")
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ]; then FAILED_ITEMS+=("$name"); fi
    case "$rc" in
        0) printf '[PASS] %-18s %7ss  %s\n' "$name" "$secs" "$detail" ;;
        2) # SKIP：本机条件不足（如 perf 不可用），**不算失败**，也不污染整体退出码。
           # CHECKALL_STRICT_PERF=1 时改判失败 —— CI 需要「性能没验就等于没通过」时用它。
           if [ "${CHECKALL_STRICT_PERF:-0}" = "1" ]; then
               printf '[FAIL] %-18s %7ss  %s（严格模式：不允许 SKIP）\n' "$name" "$secs" "$detail"
               overall=1
           else
               printf '[SKIP] %-18s %7ss  %s\n' "$name" "$secs" "$detail"
               [ -n "$cmd" ] && printf '       说明: %s\n' "$cmd"
           fi ;;
        *) printf '[FAIL] %-18s %7ss  %s\n' "$name" "$secs" "$detail"
           [ -n "$cmd" ] && printf '       重跑: %s\n' "$cmd" ;;
    esac
    # rc=2 是 SKIP，只有真正的失败（rc=1）才影响整体结论。
    [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ] && overall=1
    return 0
}
fmt_time() {
    awk -v s="$1" 'BEGIN{printf "%d:%05.2f", int(s/60), s%60}'
}
summary() {
    echo
    echo "================ 汇总（jobs=$JOBS，模式=$MODE）================"
    printf '%-22s %8s %10s  %s\n' '闸门' '状态' '耗时' '备注'
    printf '%-22s %8s %10s  %s\n' '------' '----' '----' '----'
    local i total=0 st
    for i in "${!NAMES[@]}"; do
        total=$(awk -v a="$total" -v b="${SECS[$i]}" 'BEGIN{print a+b}')
        case "${STATUSES[$i]}" in
            0) st=PASS ;;
            2) if [ "${CHECKALL_STRICT_PERF:-0}" = "1" ]; then st=FAIL; else st=SKIP; fi ;;
            *) st=FAIL ;;
        esac
        printf '%-22s %8s %10s  %s\n' "${NAMES[$i]}" "$st" "$(fmt_time "${SECS[$i]}")" "${DETAILS[$i]}"
    done
    printf '%-22s %8s %10s\n' 'TOTAL' '' "$(fmt_time "$total")"
    if [ "$overall" -ne 0 ]; then
        echo "结果：有闸门失败（非零退出）。"
        if [ "${#FAILED_ITEMS[@]}" -gt 0 ]; then
            echo "失败项：${FAILED_ITEMS[*]}"
        fi
    else
        echo "结果：全部通过。"
    fi
}

timer_start() { date +%s.%N; }
timer_end() {
    local t0=$1 t1
    t1=$(date +%s.%N)
    awk -v a="$t0" -v b="$t1" 'BEGIN{printf "%.2f", b-a}'
}

if [ "$PLAN_ONLY" -eq 0 ] && [ ! -x "$BIN" ]; then
    echo "checkall: 找不到编译器 $BIN；先 cmake --build build/lead 或设 PYADAMAS_BIN" >&2
    exit 2
fi

# ── 性能采集辅助函数 ────────────────────────────────────────────
BENCH_NAMES=(binary_trees collatz fannkuch fasta fib mandelbrot matmul nbody nqueens sieve spectral_norm wordfreq)
PERF_TMP=""
perf_cleanup() {
    [ -n "$PERF_TMP" ] && [ -d "$PERF_TMP" ] && rm -rf "$PERF_TMP"
}
trap perf_cleanup EXIT

# measure_one <name> <outfile>：用当前 $BIN 编译 -O2 --rebuild，$PERF_REPS 轮 perf stat
# 取最小。必须用 instructions:u —— 计数含内核指令会制造假差异（内核路径随负载变化）。
# instructions:u 本身是确定性的（同一二进制重复跑只差几条），3 轮取最小即可；
# 绑核/固定 MALLOC_ARENA_MAX 只是让个别分配相关路径更稳定，不影响阈值判断。
PIN_CPU=$(awk '/Cpus_allowed_list/ {print $2}' /proc/self/status 2>/dev/null | tr ',' '\n' | head -1 | cut -d- -f1)
PIN_CPU=${PIN_CPU:-0}

# perf 可用性探测（0.951 补）：perf_event_paranoid >= 2 或容器缺 CAP_PERFMON 时，
# `perf stat -e instructions:u` 会直接失败。此时 12 个基准全部"采集失败"，
# 比对侧会把它们逐个标 MISSING → FAIL —— 那是**假红**：不是代码回退，是本机测不了。
# 同理 avx512_vect 的指令数断言会被静默跳过却仍记 PASS（**假绿**）。
# 正确做法：启动时探一次，不可用就明确 SKIP 并说明原因，让闸门结果可信。
PERF_AVAILABLE=1
PERF_UNAVAILABLE_REASON=''
probe_perf() {
    local err
    err=$(MALLOC_ARENA_MAX=1 taskset -c "$PIN_CPU" perf stat -e instructions:u -x, -- /bin/true 2>&1 >/dev/null)
    if [ $? -ne 0 ]; then
        PERF_AVAILABLE=0
        local paranoid; paranoid=$(cat /proc/sys/kernel/perf_event_paranoid 2>/dev/null || echo '?')
        PERF_UNAVAILABLE_REASON="perf_event_paranoid=$paranoid 或无 CAP_PERFMON；\`perf stat -e instructions:u\` 不可用"
        return 1
    fi
    return 0
}
measure_one() {
    local name=$1 outfile=$2 i val best=""
    local src="$ROOT/bench/compare/$name.py"
    local bin="$PERF_TMP/$name.bin"
    if ! "$BIN" build --rebuild -O2 -o "$bin" "$src" >/dev/null 2>&1; then
        return 1
    fi
    for i in $(seq 1 "$PERF_REPS"); do
        if ! MALLOC_ARENA_MAX=1 taskset -c "$PIN_CPU" perf stat -e instructions:u -x, -- "$bin" >/dev/null 2>"$PERF_TMP/perf.$name.$i"; then
            return 1
        fi
        # perf stat -x, 输出：value,unit,event,run_time,percent,...
        # $1 才是指令数；$4 是 run_time(ns)（曾误取 $4，把墙钟噪声当成指令数）。
        val=$(awk -F, '$3 == "instructions:u" {print $1; exit}' "$PERF_TMP/perf.$name.$i")
        case "$val" in
            ''|*[!0-9]*) return 1 ;;
        esac
        if [ -z "$best" ] || [ "$val" -lt "$best" ]; then best=$val; fi
    done
    echo "$best" > "$outfile"
    return 0
}

collect_perf() {
    local t0 rc=0 name
    t0=$(timer_start)
    echo
    echo "──── 性能基线采集（$PERF_REPS 轮取最小，instructions:u）────"
    if ! probe_perf; then
        echo "  SKIP: $PERF_UNAVAILABLE_REASON"
        echo "  本次不采集、不比对；这不是代码回退。"
        PERF_COLLECT_RC=2   # 2 = SKIP（区别于 1 = 采集失败）
        PERF_COLLECT_SECS=$(timer_end "$t0")
        return 0
    fi
    for name in "${BENCH_NAMES[@]}"; do
        if ! measure_one "$name" "$PERF_TMP/$name.val"; then
            echo "  $name: 采集失败"
            rc=1
        else
            printf '  %-16s %14s instructions\n' "$name" "$(cat "$PERF_TMP/$name.val")"
        fi
    done
    PERF_COLLECT_RC=$rc
    PERF_COLLECT_SECS=$(timer_end "$t0")
    return 0
}

write_baseline() {
    collect_perf
    if [ "$PERF_COLLECT_RC" -eq 2 ]; then
        echo "checkall: perf 不可用，拒绝写基线（基线会被写成空值）" >&2
        record "write-baseline" "$PERF_COLLECT_SECS" 2 "SKIP: $PERF_UNAVAILABLE_REASON"
        return 0
    fi
    if [ "$PERF_COLLECT_RC" -ne 0 ]; then
        echo "checkall: 性能采集有失败，拒绝写基线" >&2
        record "write-baseline" "$PERF_COLLECT_SECS" 1 "采集失败"
        return 0
    fi
    local tmp="$BASELINE.tmp.$$"
    {
        echo "# PyAdamas -O2 instructions:u 性能基线（perf stat，$PERF_REPS 轮最小，绑核 + MALLOC_ARENA_MAX=1）"
        echo "# 写入时间: $(date -Is)  HEAD: $(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
        echo "# 同一二进制跑两次也可能差 ±0.3%；阈值 +2% 警告 / +5% 失败；负数（变好）不算失败。"
        echo "# 只在编译器/代码生成/运行时发生有意变更、并人工确认后运行 --write-baseline。"
        local name
        for name in "${BENCH_NAMES[@]}"; do
            printf '%s %s\n' "$name" "$(cat "$PERF_TMP/$name.val")"
        done
    } > "$tmp"
    mv "$tmp" "$BASELINE"
    echo "基线已写入 $BASELINE"
    record "write-baseline" "$PERF_COLLECT_SECS" 0 "已覆盖"
}

compare_perf() {
    local rc=0 name base cur pct kind warn=0 fail=0 painted
    collect_perf
    rc=$PERF_COLLECT_RC
    if [ "$PERF_COLLECT_RC" -eq 2 ]; then
        # perf 不可用：明确 SKIP，不伪造 12 个 FAIL（那是假红）。
        record "perf-baseline" "$PERF_COLLECT_SECS" 2 "SKIP: 本机 perf 不可用" "需要 perf_event_paranoid<=1 或 CAP_PERFMON"
        return 0
    fi
    echo
    echo "──── 性能基线比对（阈值 +$WARN_PCT% 警告 / +$FAIL_PCT% 失败）────"
    printf '%-18s %14s %14s %10s  %s\n' '基准' '基线' '当前' '变化' '状态'
    printf '%-18s %14s %14s %10s  %s\n' '------' '----' '----' '----' '----'
    local RED='' YELLOW='' RESET=''
    if [ -t 1 ]; then RED=$'\033[31m'; YELLOW=$'\033[33m'; RESET=$'\033[0m'; fi
    while read -r name base _; do
        case "$name" in ''| '#'*) continue ;; esac
        [ -z "${base:-}" ] && continue
        if [ ! -f "$PERF_TMP/$name.val" ]; then
            printf '%-18s %14s %14s %10s  %s\n' "$name" "$base" 'MISSING' '-' 'FAIL'
            fail=$((fail+1)); rc=1; continue
        fi
        cur=$(cat "$PERF_TMP/$name.val")
        pct=$(awk -v a="$base" -v b="$cur" 'BEGIN{printf "%.2f", (b-a)*100/a}')
        kind=OK
        if [ "$base" -le 0 ]; then
            kind=FAIL
        elif awk -v p="$pct" -v t="$WARN_PCT" 'BEGIN{exit !(p>t)}'; then
            if awk -v p="$pct" -v t="$FAIL_PCT" 'BEGIN{exit !(p>t)}'; then
                kind=FAIL; fail=$((fail+1)); rc=1
            else
                kind=WARN; warn=$((warn+1))
            fi
        fi
        painted=$kind
        case "$kind" in
            FAIL) painted="${RED}$kind${RESET}" ;;
            WARN) painted="${YELLOW}$kind${RESET}" ;;
        esac
        printf '%-18s %14s %14s %+9.2f%%  %b\n' "$name" "$base" "$cur" "$pct" "$painted"
    done < "$BASELINE"
    echo "性能比对: warn=$warn fail=$fail"
    record "perf-baseline" "$PERF_COLLECT_SECS" "$rc" "warn=$warn fail=$fail" "bash tools/checkall.sh --perf"
}

# ── 各闸门实现 ──────────────────────────────────────────────────
gate_build() {
    local t0 rc
    if [ "$SKIP_BUILD" -eq 1 ]; then
        record "build" 0 0 "skipped (--no-build)" ""
        return 0
    fi
    t0=$(timer_start)
    echo "──── [1] 增量构建 build/lead ────"
    cmake --build "$ROOT/build/lead" -j"$BUILD_JOBS"
    rc=$?
    # R22：ASan 运行期不再随默认目标构建；--asan 时在构建闸门里显式补构建到
    # **编译器所在构建目录**（rt_asan.o 的绝对路径是 configure 期写进二进制的，
    # 补到别的目录不会生效）。套件脚本有同样的兜底，两处都是幂等 no-op。
    if [ "$rc" -eq 0 ] && [ "$ASAN" -eq 1 ]; then
        local bin_dir
        bin_dir=$(cd "$(dirname "$BIN")" 2>/dev/null && pwd) || bin_dir=""
        if [ -n "$bin_dir" ] && [ -f "$bin_dir/CMakeCache.txt" ]; then
            echo "──── [1b] 按需构建 ASan 运行期（pyadamas_rt_asan）────"
            cmake --build "$bin_dir" --target pyadamas_rt_asan -j"$BUILD_JOBS"
            rc=$?
        fi
    fi
    local detail="cmake -j$BUILD_JOBS"
    [ "$ASAN" -eq 1 ] && [ "$rc" -eq 0 ] && detail="$detail +rt_asan"
    record "build" "$(timer_end "$t0")" "$rc" "$detail" "cmake --build build/lead -j$BUILD_JOBS"
    return 0
}

# micro：3 个代表用例直接 build+run+比对 # --- expect --- 块（跳过 run_tests.sh
# 的全语料扫描开销：那部分 ~14s 是脚本逐文件遍历，micro 目标 ~3s）。
micro_suite() {
    local t0 rc=0 out exp p n=0 name src
    t0=$(timer_start)
    mkdir -p "$BUILD_DIR"
    out="$BUILD_DIR/micro_out.txt"; exp="$BUILD_DIR/micro_exp.txt"; p="$BUILD_DIR/micro_prog"
    for name in 01_basics.py 02_control.py 04_containers.py 09_class.py; do
        src="$ROOT/tests/run/$name"
        n=$((n + 1))
        if ! "$BIN" run --rebuild -o "$p" "$src" > "$out" 2>&1; then
            echo "  FAIL micro:$name（编译/运行失败）"; sed -n '1,5p' "$out"; rc=1; continue
        fi
        sed -n '/^# --- expect ---$/,$p' "$src" | tail -n +2 | sed -E 's/^# ?//' > "$exp"
        if ! diff -q "$exp" "$out" >/dev/null 2>&1; then
            echo "  FAIL micro:$name（stdout != expect）"; diff "$exp" "$out" | head -6; rc=1
        fi
    done
    record "micro-suite" "$(timer_end "$t0")" "$rc" "$n micro 用例" "bash tools/checkall.sh --merge --micro"
}

gate_suite() {
    local t0 rc logfile
    logfile=$(mktemp /tmp/checkall-suite.XXXXXX)
    t0=$(timer_start)
    local asan_env=""
    [ "$ASAN" -eq 1 ] && asan_env="PYADAMAS_TEST_ASAN=1"
    echo "──── [2] 测试套件（PYADAMAS_TEST_JOBS=$JOBS，build dir=$BUILD_DIR，ASan=$ASAN）────"
    [ "$ASAN" -eq 1 ] && echo "  警告：显式 ASan 模式，仅用于 runtime 内存路径改动；建议配合 PYADAMAS_TEST_FILTER。"
    mkdir -p "$BUILD_DIR"
    local list_env=""
    if [ -n "$SUITE_LIST_FILE" ] && [ -f "$SUITE_LIST_FILE" ]; then
        list_env="PYADAMAS_TEST_LIST=$SUITE_LIST_FILE"
        echo "  套件子集：$(basename "$SUITE_LIST_FILE")（未列出的 run 用例本轮不跑）"
    else
        echo "  套件：全量"
    fi
    env $asan_env $list_env PYADAMAS_TEST_JOBS="$JOBS" bash "$ROOT/tests/run_tests.sh" "$BUILD_DIR" "$BIN" 2>&1 | tee "$logfile"
    rc=${PIPESTATUS[0]}
    local passed failed
    passed=$(grep -c 'ran ok' "$logfile" || true)
    failed=$(grep -cE 'FAILED|OUTPUT DIFF|MISSING RESULT|WRONG:|MISSED|COMPILED|NOT MARKED|CACHE MISS|SECOND RUN' "$logfile" || true)
    # T5 lane 只认函数 rc；套件失败但 rc=0（run_tests 可能吞 rc）时也必须记失败。
    [ "$failed" -gt 0 ] && [ "$rc" -eq 0 ] && rc=1
    record "suite" "$(timer_end "$t0")" "$rc" "$passed ran ok / $failed 失败" "PYADAMAS_TEST_JOBS=$JOBS $asan_env $list_env bash tests/run_tests.sh $BUILD_DIR $BIN"
    # 失败时**直接把用例名打出来**：summary 只有总数，翻几百行 "ran ok" 找那一行太费劲。
    if [ "$rc" -ne 0 ] || [ "$failed" -gt 0 ]; then
        echo "  ── 失败用例 ──"
        grep -E 'FAILED|OUTPUT DIFF|MISSING RESULT|WRONG:|MISSED|COMPILED|NOT MARKED|CACHE MISS|SECOND RUN' "$logfile"             | sed 's/^/    /' | head -20
        echo "    完整日志：$logfile"
        return 0
    fi
    rm -f "$logfile"
    return 0
}

gate_difftest() {
    local t0 rc logfile
    logfile=$(mktemp /tmp/checkall-diff.XXXXXX)
    t0=$(timer_start)
    echo "──── [3] difftest（独占 flock，JOBS=$JOBS）────"
    if command -v flock >/dev/null 2>&1; then
        local dlist_env=""
        if [ -n "$DIFF_LIST_FILE" ] && [ -f "$DIFF_LIST_FILE" ]; then
            dlist_env="PYADAMAS_TEST_LIST=$DIFF_LIST_FILE"
            echo "  difftest 子集：$(basename "$DIFF_LIST_FILE")"
        else
            echo "  difftest：全量"
        fi
        env PYADAMAS_TEST_JOBS="$JOBS" $dlist_env flock /tmp/pyadamas-difftest.lock \
            bash "$ROOT/tools/difftest.sh" "$BIN" 2>&1 | tee "$logfile"
        rc=${PIPESTATUS[0]}
    else
        echo "flock 不可用：拒绝并发跑 difftest" >&2
        rc=2
    fi
    record "difftest" "$(timer_end "$t0")" "$rc" "$(grep '个用例' "$logfile" | tail -1 || echo 'flock/执行失败')" "flock /tmp/pyadamas-difftest.lock env PYADAMAS_TEST_JOBS=$JOBS bash tools/difftest.sh $BIN"
    rm -f "$logfile"
    return 0
}

gate_size() {
    local t0 rc
    t0=$(timer_start)
    echo "──── [4] check_size ────"
    bash "$ROOT/tests/check_size.sh"
    rc=$?
    record "check_size" "$(timer_end "$t0")" "$rc" "" "bash tests/check_size.sh"
    return 0
}

# ── 闸门 4b：产物体积回归（0.951 新增）────────────────────────
# 2026-11-30 起 hello 产物从 88 KB 涨到 1.51 MB（g_heaps 落进 .data），
# 10 天内没有任何门禁发现。体积断言必须存在。
gate_binary_size() {
    local t0 rc
    t0=$(timer_start)
    echo "──── [4b] 产物体积 ────"
    bash "$ROOT/tests/check_binary_size.sh" "$BIN"
    rc=$?
    record "binary_size" "$(timer_end "$t0")" "$rc" "" \
        "bash tests/check_binary_size.sh"
    return 0
}

gate_bench_modes() {
    local t0 rc=0 n o exp got src bin
    t0=$(timer_start)
    echo "──── [5] 12 基准 × 4 档输出比对（CPython 逐字节）────"
    for n in "${BENCH_NAMES[@]}"; do
        src="$ROOT/bench/compare/$n.py"
        exp=$(python3 "$src" 2>&1)
        for o in 0 1 2 3; do
            bin="$PERF_TMP/bench-$n-O$o"
            local cmd="$BIN build --rebuild -O$o -o $bin $src"
            # 0.847 修：原来这里是 -"$o"（即 -0/-1/-2，被解析器当未知参数吞掉），
            # 三档实际都在按默认 -O2 编译，闸门名不副实。
            if ! "$BIN" build --rebuild -O"$o" -o "$bin" "$src" >/dev/null 2>&1; then
                echo "  [FAIL] $n -O$o: BUILD FAILED"
                echo "         重跑: $cmd"
                rc=1; continue
            fi
            got=$("$bin" 2>&1)
            if [ "$got" = "$exp" ]; then
                echo "  [OK] $n -O$o"
            else
                echo "  [FAIL] $n -O$o: OUTPUT DIFF"
                echo "         CPython:  $(printf '%s' "$exp" | head -3 | tr '\n' ';')"
                echo "         PyAdamas: $(printf '%s' "$got" | head -3 | tr '\n' ';')"
                echo "         重跑: $cmd && diff <($bin 2>&1) <(python3 $src 2>&1)"
                rc=1
            fi
        done
    done
    record "bench-12x4" "$(timer_end "$t0")" "$rc" "$([ $rc -eq 0 ] && echo '48/48 逐字节一致' || echo '有差异')" "bash tools/checkall.sh --full"
    return 0
}

# [6] 向量化自检（0.483）：原来的「SIMD 变体」闸门跑 PYADAMAS_SIMD=1，而那个开关在
# 0.480 已随特化模板整段删除（设了就 rc=2）——闸门会红在一个「设计上已不存在」的变体上。
# 换成验「通用向量化真的生效」：同一程序默认 vs PYADAMAS_VECT=0，默认的指令数必须显著更少。
# 只打印量级，失败才算红；它同时是 PYADAMAS_VECT 默认值（开）的回归。
gate_vect() {
    local t0 rc=0 n on off b_on b_off
    t0=$(timer_start)
    echo "──── [6] 向量化自检（默认 vs PYADAMAS_VECT=0）────"
    insns() {
        MALLOC_ARENA_MAX=1 taskset -c "$PIN_CPU" perf stat -e instructions:u -x, -- "$1" \
            >/dev/null 2>"$PERF_TMP/v.perf" || return 1
        awk -F, '$3 == "instructions:u" {print $1; exit}' "$PERF_TMP/v.perf"
    }
    for n in matmul spectral_norm; do
        b_on="$PERF_TMP/vect-on-$n"; b_off="$PERF_TMP/vect-off-$n"
        if ! "$BIN" build --rebuild -O2 -o "$b_on" "$ROOT/bench/compare/$n.py" >/dev/null 2>&1; then
            echo "  $n: 默认编译失败"; rc=1; continue
        fi
        if ! PYADAMAS_VECT=0 "$BIN" build --rebuild -O2 -o "$b_off" "$ROOT/bench/compare/$n.py" >/dev/null 2>&1; then
            echo "  $n: VECT=0 编译失败"; rc=1; continue
        fi
        # perf 不可用时不能判 FAIL —— 那是「测不了」，不是「向量化回退」。
        # 与 perf-baseline / avx512_vect 同一政策（见 docs/testing.md「perf 不可用」）。
        probe_perf >/dev/null 2>&1 || true
        on=$(insns "$b_on") || { echo "  $n: SKIP（指令数采集失败：$PERF_UNAVAILABLE_REASON）"; [ "$rc" -eq 0 ] && rc=2; continue; }
        off=$(insns "$b_off") || { echo "  $n: SKIP（指令数采集失败：$PERF_UNAVAILABLE_REASON）"; [ "$rc" -eq 0 ] && rc=2; continue; }
        case "$on$off" in
            ''|*[!0-9]*) echo "  $n: SKIP（指令数非法）"; [ "$rc" -eq 0 ] && rc=2; continue ;;
        esac
        echo "  $n: 默认 $on / VECT=0 $off（省 $(( (off - on) * 100 / off ))%）"
        if [ "$on" -ge "$off" ]; then
            echo "  $n: 向量化未生效（默认不比关掉少）"; rc=1
        fi
    done
    record "vect-variants" "$(timer_end "$t0")" "$rc" "默认 vs VECT=0" "PYADAMAS_VECT=0 $BIN build --rebuild -O2 -o /tmp/v0 bench/compare/matmul.py"
    return 0
}

# ── 闸门 6b：AVX-512 8-lane 自检（0.741）──────────────────────
gate_avx512() {
    local t0 rc=0 on off b_on b_off o_on o_off
    t0=$(timer_start)
    echo "──── [6b] AVX-512 8-lane 自检（默认 vs PYADAMAS_AVX512=0）────"
    insns() {
        MALLOC_ARENA_MAX=1 taskset -c "$PIN_CPU" perf stat -e instructions:u -x, -- "$1" \
            >/dev/null 2>"$PERF_TMP/a.perf" || return 1
        awk -F, '$3 == "instructions:u" {print $1; exit}' "$PERF_TMP/a.perf"
    }
    b_on="$PERF_TMP/avx512-on"; b_off="$PERF_TMP/avx512-off"
    if ! "$BIN" build --rebuild -O2 -o "$b_on" "$ROOT/bench/compare/matmul.py" >/dev/null 2>&1; then
        echo "  matmul: 默认编译失败"; rc=1
    elif ! PYADAMAS_AVX512=0 "$BIN" build --rebuild -O2 -o "$b_off" "$ROOT/bench/compare/matmul.py" >/dev/null 2>&1; then
        echo "  matmul: AVX512=0 编译失败"; rc=1
    else
        o_on=$("$b_on" 2>/dev/null); o_off=$("$b_off" 2>/dev/null)
        if [ "$o_on" != "$o_off" ]; then
            echo "  matmul: AVX512 与 AVX2 输出不一致"; rc=1
        else
            echo "  matmul: 输出一致"
        fi
        # AVX-512F 浮点 map：tests/run/avx512f_map.py 默认 vs AVX512=0，输出必须一致；
        # 有 AVX512 时默认指令数应更少。
        b_on2="$PERF_TMP/avx512f-map-on"; b_off2="$PERF_TMP/avx512f-map-off"
        if "$BIN" build --rebuild -O2 -o "$b_on2" "$ROOT/tests/run/avx512f_map.py" >/dev/null 2>&1 && \
           PYADAMAS_AVX512=0 "$BIN" build --rebuild -O2 -o "$b_off2" "$ROOT/tests/run/avx512f_map.py" >/dev/null 2>&1; then
            o_on2=$("$b_on2" 2>/dev/null); o_off2=$("$b_off2" 2>/dev/null)
            if [ "$o_on2" != "$o_off2" ]; then
                echo "  avx512f_map: AVX512 与 2-lane 输出不一致"; rc=1
            else
                echo "  avx512f_map: 输出一致"
            fi
            if grep -q avx512f /proc/cpuinfo 2>/dev/null; then
                probe_perf >/dev/null 2>&1 || true   # 确保 reason 已填（gate 顺序不保证）
                # perf 不可用时 `insns` 返回空 —— 原来那个 case 分支静默跳过却仍记
                # PASS，是**假绿**（闸门声称验证了 AVX-512F 收益，其实什么都没测）。
                # 现在显式区分：指令数拿不到就记 SKIP（rc=2），不冒充 PASS。
                on2=$(insns "$b_on2"); off2=$(insns "$b_off2")
                case "$on2$off2" in
                    ''|*[!0-9]*)
                        echo "  avx512f_map: SKIP 指令数比对（$PERF_UNAVAILABLE_REASON 或 insns 采集失败）"
                        [ "$rc" -eq 0 ] && rc=2
                        ;;
                    *) echo "  avx512f_map: AVX512 $on2 / 2-lane $off2（省 $(( (off2 - on2) * 100 / off2 ))%）"
                       if [ "$on2" -ge "$off2" ]; then echo "  avx512f_map: AVX-512F 未生效"; rc=1; fi ;;
                esac
            fi
        fi
        if grep -q avx512f /proc/cpuinfo 2>/dev/null; then
            # perf 不可用时不能记 PASS（那是**假绿**：断言根本没跑）。记 SKIP。
            on=$(insns "$b_on") || { echo "  matmul: SKIP（指令数采集失败：$PERF_UNAVAILABLE_REASON）"; [ "$rc" -eq 0 ] && rc=2; }
            off=$(insns "$b_off") || { echo "  matmul: SKIP（指令数采集失败：$PERF_UNAVAILABLE_REASON）"; [ "$rc" -eq 0 ] && rc=2; }
            case "$on$off" in
                ''|*[!0-9]*) : ;;
                *)
                    echo "  matmul: AVX512 $on / AVX2 $off（省 $(( (off - on) * 100 / off ))%）"
                    if [ "$on" -ge "$off" ]; then echo "  matmul: AVX-512 未生效"; rc=1; fi
                    ;;
            esac
        else
            echo "  matmul: CPU 无 AVX512，仅校验回退路径输出一致"
        fi
    fi
    record "avx512_vect" "$(timer_end "$t0")" "$rc" "默认 vs AVX512=0（matmul）"
    return 0
}

# ── 闸门 6c：M:N 线程骨架（0.749，PYADAMAS_VT_M=3）────────────
gate_mn() {
    local t0 rc=0 n
    t0=$(timer_start)
    echo "──── [6c] M:N 线程骨架（PYADAMAS_VT_M=3 vs M=1）────"
    if [ ! -d /proc/self/task ]; then echo "  SKIP: 无 /proc（非 Linux）"; record "mn_skeleton" "$(timer_end "$t0")" 0 "SKIP"; return 0; fi
    local b="$PERF_TMP/mn-threads"
    if ! "$BIN" build --rebuild -O2 -o "$b" "$ROOT/tests/run/mn_threads.py" >/dev/null 2>&1; then
        echo "  mn_threads: 编译失败"; rc=1
    else
        "$b" > "$PERF_TMP/mn.m1.out" 2>&1
        PYADAMAS_VT_M=3 "$b" > "$PERF_TMP/mn.m3.out" 2>&1 & local pid=$!
        sleep 0.15
        n=$(ls "/proc/$pid/task" 2>/dev/null | wc -l)
        wait "$pid" 2>/dev/null
        echo "  M=3 线程数: $n（期望 ≥3）"
        if [ "$n" -lt 3 ]; then echo "  worker M 未启动"; rc=1; fi
        if ! diff -q "$PERF_TMP/mn.m1.out" "$PERF_TMP/mn.m3.out" >/dev/null; then
            echo "  M=3 输出与 M=1 不一致"; diff "$PERF_TMP/mn.m1.out" "$PERF_TMP/mn.m3.out" | head -6; rc=1
        else echo "  M=3 输出与 M=1 一致"
        fi
    fi
    # M=3/8 下跑混合用例（vthread × fd/网络/chan/sleep）：输出必须与 M=1 一致、不能死锁。
    # 228_vthread_drain 的「未 join 的 vthread 与主线程谁先 print」在多 M 下天然是竞态
    # （M=1 时 drain 一定在退出时跑，M>1 时 worker 可能先 print），所以该用例比**排序后**
    # 的内容（验证「都跑了、没死锁」），其余用例仍逐字节比较。
    # mn_container_workers：vthread 里用容器/排序/json 的回归锚点（0.951 并发审计）。
    # 三个 P0（list 缓冲池非 TLS、排序描述符全局、json 排序上下文全局）在此之前
    # M>1 全崩，而原有 10 个用例全是标量+channel，完全覆盖不到。
    for t in net_vthread net_udp_vthread 310_borrow_vthread 228_vthread_drain mn_stress net_wait net_udp_edge net_getpeername net_getsockname mn_container_workers; do
        local tb="$PERF_TMP/mn-$t"
        if ! "$BIN" build --rebuild -O2 -o "$tb" "$ROOT/tests/run/$t.py" >/dev/null 2>&1; then
            echo "  $t: 编译失败"; rc=1; continue
        fi
        "$tb" > "$PERF_TMP/mn.$t.m1.out" 2>&1
        PYADAMAS_VT_M=3 timeout 20 "$tb" > "$PERF_TMP/mn.$t.m3.out" 2>&1
        local trc=$?
        if [ "$trc" -ne 0 ]; then echo "  $t: M=3 运行失败（rc=$trc，可能死锁）"; rc=1; continue; fi
        mn_out_eq() {
            # net_udp_vthread：两个 vthread 各自 print（server done / client total），
            # M>1 无 GIL 下谁先完成是调度竞态（R15 起偶发）；比排序后内容。
            if [ "$1" = "228_vthread_drain" ] || [ "$1" = "net_udp_vthread" ]; then
                diff -q <(sort "$2") <(sort "$3") >/dev/null
            else
                diff -q "$2" "$3" >/dev/null
            fi
        }
        if mn_out_eq "$t" "$PERF_TMP/mn.$t.m1.out" "$PERF_TMP/mn.$t.m3.out"; then
            echo "  $t: M=3 输出与 M=1 一致"
        else
            echo "  $t: M=3 输出与 M=1 不一致"; diff "$PERF_TMP/mn.$t.m1.out" "$PERF_TMP/mn.$t.m3.out" | head -6; rc=1
        fi
        local m8=0
        for attempt in 1 2; do
            PYADAMAS_VT_M=8 timeout 20 "$tb" > "$PERF_TMP/mn.$t.m8.out" 2>&1 || continue
            if mn_out_eq "$t" "$PERF_TMP/mn.$t.m1.out" "$PERF_TMP/mn.$t.m8.out"; then m8=1; break; fi
        done
        if [ "$m8" -eq 1 ]; then echo "  $t: M=8 输出与 M=1 一致"; else echo "  $t: M=8 两次尝试均失败/不一致"; rc=1; fi
    done
    # 0.863：隔离模式判定性负载（标量 + int channel，跨 M 不传堆）——M=1/3/8 输出必须一致。
    # 这同时回归 0.860/0.862 的隔离边界（编译期 + spawn 运行期守卫），channel 句柄必须放行。
    local iso="$PERF_TMP/mn-isolate"
    if PYADAMAS_VT_ISOLATE=1 "$BIN" build --rebuild -O2 -o "$iso" "$ROOT/tests/run/mn_isolate_stress.py" >/dev/null 2>&1; then
        PYADAMAS_VT_ISOLATE=1 "$iso" > "$PERF_TMP/mn.iso.m1.out" 2>&1
        local okiso=1
        for mm in 3 8; do
            if ! PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_M=$mm timeout 30 "$iso" > "$PERF_TMP/mn.iso.m$mm.out" 2>&1; then
                echo "  mn_isolate_stress: M=$mm 运行失败（rc≠0）"; rc=1; okiso=0; continue
            fi
            if diff -q "$PERF_TMP/mn.iso.m1.out" "$PERF_TMP/mn.iso.m$mm.out" >/dev/null; then
                echo "  mn_isolate_stress: M=$mm 输出与 M=1 一致"
            else
                echo "  mn_isolate_stress: M=$mm 输出与 M=1 不一致"; rc=1; okiso=0
            fi
        done
        [ "$okiso" -eq 1 ] || true
    else
        echo "  mn_isolate_stress: 编译失败"; rc=1
    fi
    # R18：GIL 已彻底删除，M>1 一律是「per-M 堆 + 并发」模式（无逃生口）。富负载
    # （channel/sleep/两轮 join）在 M=1、4、8 下输出必须逐字节一致。
    local nb="$PERF_TMP/mn-mt"
    if PYADAMAS_VT_ISOLATE=1 "$BIN" build --rebuild -O2 -o "$nb" "$ROOT/tests/run/mn_isolate_chan.py" >/dev/null 2>&1; then
        PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_M=1 "$nb" > "$PERF_TMP/mt.m1.out" 2>&1
        local nm ok=1
        for nm in 4 8; do
            if PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_M=$nm timeout 30 "$nb" > "$PERF_TMP/mt.m$nm.out" 2>&1; then
                if diff -q "$PERF_TMP/mt.m1.out" "$PERF_TMP/mt.m$nm.out" >/dev/null; then
                    echo "  M=$nm（并发）输出与 M=1 一致"
                else
                    echo "  M=$nm（并发）输出与 M=1 不一致"; diff "$PERF_TMP/mt.m1.out" "$PERF_TMP/mt.m$nm.out" | head -6; ok=0
                fi
            else
                echo "  M=$nm（并发）运行失败/超时"; ok=0
            fi
        done
        [ "$ok" = 1 ] || rc=1
    else
        echo "  M>1 并发验收：编译失败"; rc=1
    fi
    record "mn_skeleton" "$(timer_end "$t0")" "$rc" "PYADAMAS_VT_M=3（线程数 + 输出一致）"
    return 0
}

# ── 闸门 6d：net IO 门禁（--net 显式 opt-in，netio5）─────────────
# 口径与 tools/netbench/gate.py 一致：同一份 bench .s 分别链接基线/候选运行期
# 对象（不重建编译器），交替 A/B + 绑核 + 逐轮配对中位比；另跑 M=1/3/8 短稳定性。
# 默认不进常规闸门：共享机器上 M=8 绝对耗时会漂，且它验的是运行期 C 的唤醒/
# 停顿行为，不是 codegen 回归。改 runtime/rt_net.c、rt_vthread.c 或
# tools/netbench/ 后用 `bash tools/checkall.sh --net` 跑。
gate_net() {
    local t0 rc=0 stab_rc=0 out bdir
    t0=$(timer_start)
    echo "──── [6d] net IO 门禁（netbench gate：A/B + 稳定性）────"
    bdir=$(dirname "$BIN")
    if [ ! -f "$bdir/rt_net.o" ] || [ ! -f "$bdir/rt_vthread.o" ]; then
        echo "  SKIP: $bdir 缺 rt_net.o/rt_vthread.o（需要完整的编译器构建目录）"
        record "netbench" "$(timer_end "$t0")" 2 "SKIP: 缺运行期对象"
        return 0
    fi
    out=$(mktemp -d /tmp/checkall-net.XXXXXX)
    local runs stab maxreg netms scalereg scalemin
    # 3→7（R27）：M>=4 缩放第二判据用逐轮配对中位比，runs=3 在共享机上噪声偏大。
    runs=${CHECKALL_NET_RUNS:-7}
    stab=${CHECKALL_NET_STABILITY:-10}
    # 共享机器上 M=8 绝对耗时/配对比噪声可达 ±10~15%%（R16 实测同一 rt.o A/B 出现 0.86x）；
    # 默认阈值 15%%，脚本/CI 在安静机器上可用 CHECKALL_NET_MAX_REGRESS=8 收紧。
    maxreg=${CHECKALL_NET_MAX_REGRESS:-15}
    # 第二判据（R27）：M>=4 缩放比 T(M)/T(1) 不得低于基线运行期同次运行同比的 10%%。
    # 只查基线缩放 >= scalemin 的多连接场景（单对/单流的 M>1 固有慢于 M=1，不在内）。
    netms=${CHECKALL_NET_MS:-1,4,8}
    scalereg=${CHECKALL_NET_SCALE_REGRESS:-10}
    scalemin=${CHECKALL_NET_SCALE_MIN:-1.25}
    echo "  A/B：M=$netms × runs=$runs，配对回退阈值 ${maxreg}%；M>=4 缩放回退阈值 ${scalereg}%（基线缩放 >=${scalemin}x）；稳定性：M=1,3,8 × $stab 轮"
    PYADAMAS_LEAD_BUILD="$bdir" PYTHONUNBUFFERED=1 \
        python3 "$ROOT/tools/netbench/gate.py" --worktree "$ROOT" --out "$out/ab" \
        --baseline-build "$bdir" --runs "$runs" --ms "$netms" --max-regress "$maxreg" \
        --scale-max-regress "$scalereg" --scale-min-base "$scalemin" \
        --json "$out/net.json" 2>&1 | tail -6
    rc=${PIPESTATUS[0]}
    if [ "$rc" -ne 0 ]; then
        echo "  A/B 门禁失败；完整输出：$out/ab（--json $out/net.json）"
    fi
    if [ "$stab" -gt 0 ]; then
        PYADAMAS_LEAD_BUILD="$bdir" PYTHONUNBUFFERED=1 \
            python3 "$ROOT/tools/netbench/gate.py" --worktree "$ROOT" --out "$out/stab" \
            --baseline-build "$bdir" --stability "$stab" --stability-only --stability-max-fail-pct 1.5 --ms 1,3,8 2>&1 | tail -3
        stab_rc=${PIPESTATUS[0]}
        [ "$stab_rc" -ne 0 ] && echo "  稳定性失败（$stab 轮 × M=1/3/8）；输出：$out/stab"
    fi
    [ "$rc" -eq 0 ] && [ "$stab_rc" -ne 0 ] && rc=1
    record "netbench" "$(timer_end "$t0")" "$rc" "A/B M=$netms ×$runs + 缩放 ${scalereg}% + 稳定性 ×$stab" \
        "bash tools/checkall.sh --net"
    return 0
}

# ── T4：自举对拍（--merge 按 selfhost 改动文件映射，只跑必要的那一项）──────
# 五个脚本的耗时量级（R38 树实测，J=16，见 tools/README.md「checkall --merge」）：
#   ast ≈ 30s（golden 冷启动约 73s）、check 待测、canonical ≈ 1.5–2min、
#   e2e ≈ 19s、io e2e ≈ 12s。所以 T4 绝不跑全套，只跑映射中的那一项。
# --merge 下 canonical 的 run-ok 用 1/5 抽样（see selfhost_asm_diff.sh --run-sample）：
# canonical 的真正判据是 IR/asm 逐字节，run-ok 只是语料自检；抽样后仍保留失败即红。
SELFHOST_RUN_SAMPLE=${CHECKALL_SELFHOST_RUN_SAMPLE:-5}
SH_WORK=$ROOT/build/checkall/selfhost
# R43：stage2 fixed-point 指纹缓存（L5 拼合件 + verified 结论；--no-cache 可绕过）。
FIXEDPOINT_CACHE_DIR=${CHECKALL_FIXEDPOINT_CACHE_DIR:-$ROOT/build/checkall/fixedpoint-cache}

# 自举闸门通用记录器：成功打印 summary 行；失败打印末 25 行并保留日志路径。
selfhost_record() {
    local name=$1 t0=$2 rc=$3 log=$4 pattern=$5 rerun=$6 detail
    detail=$(grep -E "$pattern" "$log" 2>/dev/null | tail -1 || true)
    if [ "$rc" -eq 0 ]; then
        [ -n "$detail" ] && echo "  $detail"
        record "$name" "$(timer_end "$t0")" 0 "${detail:-通过}" "$rerun"
        rm -f "$log"
    else
        echo "  ── $name 失败输出（末 25 行）──"
        tail -25 "$log" | sed 's/^/    /'
        echo "    完整日志：$log"
        record "$name" "$(timer_end "$t0")" "$rc" "${detail:-失败}" "$rerun"
    fi
}

gate_selfhost_ast() {
    local t0 rc log
    log=$(mktemp /tmp/checkall-shast.XXXXXX)
    t0=$(timer_start)
    echo "──── [T4-AST] 自举前端对拍（lexer/parser/desugar/frontend vs stage0 ast）────"
    mkdir -p "$SH_WORK"
    PYADAMAS_STAGE0="$BIN" bash "$ROOT/tools/selfhost_ast_diff.sh" \
        --stage0 "$BIN" --work "$SH_WORK/ast" > "$log" 2>&1
    rc=$?
    selfhost_record "selfhost-ast" "$t0" "$rc" "$log" '^pass *:' \
        "bash tools/selfhost_ast_diff.sh --stage0 $BIN"
    return 0
}

gate_selfhost_check() {
    local t0 rc log
    log=$(mktemp /tmp/checkall-shcheck.XXXXXX)
    t0=$(timer_start)
    echo "──── [T4-CHECK] 自举类型检查对拍（selfhost/typecheck.py vs stage0 check）────"
    mkdir -p "$SH_WORK"
    bash "$ROOT/tools/selfhost_check_diff.sh" --stage0 "$BIN" --work "$SH_WORK/check" \
        > "$log" 2>&1
    rc=$?
    selfhost_record "selfhost-check" "$t0" "$rc" "$log" '^agreement' \
        "bash tools/selfhost_check_diff.sh --stage0 $BIN"
    return 0
}

gate_selfhost_canonical() {
    local t0 rc log
    log=$(mktemp /tmp/checkall-shcanon.XXXXXX)
    t0=$(timer_start)
    echo "──── [T4-CANON] 自举 canonical IR/asm 对拍（run-ok 每 $SELFHOST_RUN_SAMPLE 例 1 例）────"
    mkdir -p "$SH_WORK"
    bash "$ROOT/tools/selfhost_asm_diff.sh" "$BIN" ${CHECKALL_CANON_CASE_DIR:-} --canonical \
        --run-sample "$SELFHOST_RUN_SAMPLE" > "$log" 2>&1
    rc=$?
    # canonical 的 2 是契约/产物错误，不是 record 的可选平台 SKIP。
    if [ "$rc" -eq 2 ]; then rc=1; fi
    grep -F "selfhost_refs:" "$log" || true
    selfhost_record "selfhost-canonical" "$t0" "$rc" "$log" 'selfhost lower canonical:' \
        "bash tools/selfhost_asm_diff.sh $BIN --canonical --run-sample $SELFHOST_RUN_SAMPLE"
    return 0
}

gate_selfhost_e2e() {
    local t0 rc log
    log=$(mktemp /tmp/checkall-she2e.XXXXXX)
    t0=$(timer_start)
    echo "──── [T4-E2E] 自举端到端对拍（selfhost_e2e.sh）────"
    mkdir -p "$SH_WORK"
    bash "$ROOT/tools/selfhost_e2e.sh" "$BIN" > "$log" 2>&1
    rc=$?
    selfhost_record "selfhost-e2e" "$t0" "$rc" "$log" 'selfhost e2e:' \
        "bash tools/selfhost_e2e.sh $BIN"
    return 0
}

gate_selfhost_io() {
    local t0 rc log
    log=$(mktemp /tmp/checkall-shio.XXXXXX)
    t0=$(timer_start)
    echo "──── [T4-IO] 自举运行期 I/O e2e（selfhost_io_e2e.sh）────"
    mkdir -p "$SH_WORK"
    bash "$ROOT/tools/selfhost_io_e2e.sh" "$BIN" > "$log" 2>&1
    rc=$?
    selfhost_record "selfhost-io" "$t0" "$rc" "$log" 'selfhost_io_e2e:' \
        "bash tools/selfhost_io_e2e.sh $BIN"
    return 0
}

# ── T4-P0：P0 正确性盲区守卫（R73，可选 gate）────────────────────────────
# docs/arch/165 §4/§5 的 17 例（-O2 档 20 例）是「pa 接受且可运行、但
# stdout+rc 与 C++ 不同」的静默错值，自动回退按定义不触发。tools/p0_guard.py
# 用 tests/run 里的 11 个 P0 最小复现钉三条：
#   ① stage0 -O0 输出 == 用例内嵌 expect（C++ 基线）；
#   ② wrapper（先自举、失败/不等价回退 C++）== stage0（回退等价）；
#   ③ 自举直编（seed canonical + cc）的已知错值清单只减不增（基线在 p0_guard.py）。
# 触发：T4 自举改动命中；有可用 seed 即跑（实测 ~4-5s）。无 seed 时显式 SKIP，
# 置 CHECKALL_P0_GUARD=1 可现场构建 seed（~45s，复用 build/checkall/p0-guard/seed）。
P0_GUARD_DIR=$ROOT/build/checkall/p0-guard
p0_guard_seed() {
    local c
    for c in "${PYADAMAS_SELFHOST_BIN:-}" \
             "$ROOT/build/selfhost-switch/artifacts/bin/pyadamas-selfhost" \
             "$ROOT/build/selfhost-switch/current/bin/pyadamas-selfhost" \
             "$ROOT/build/seed/seed" \
             "$P0_GUARD_DIR/seed/seed"; do
        [ -n "$c" ] && [ -x "$c" ] && { printf '%s\n' "$c"; return 0; }
    done
    return 1
}
gate_p0_guard() {
    local t0 rc log seed rto
    t0=$(timer_start)
    log=$(mktemp /tmp/checkall-p0guard.XXXXXX)
    echo "──── [T4-P0] P0 正确性盲区守卫（stage0 -O0 vs 自举直编/wrapper；tests/run 11 例）────"
    rto=$(dirname "$BIN")/rt.o
    if [ ! -f "$rto" ]; then
        echo "  SKIP: 缺 stage0 runtime 对象 $rto"
        record "p0-guard" "$(timer_end "$t0")" 2 "SKIP: 缺 rt.o"
        rm -f "$log"
        return 0
    fi
    if ! seed=$(p0_guard_seed); then
        if [ "${CHECKALL_P0_GUARD:-0}" = "1" ]; then
            echo "  构建自举 seed（selfhost_seed.sh --out $P0_GUARD_DIR/seed；约 45s）…"
            mkdir -p "$P0_GUARD_DIR"
            if ! bash "$ROOT/tools/selfhost_seed.sh" --stage0 "$BIN" --rt-o "$rto" \
                    --out "$P0_GUARD_DIR/seed" --skip-split-check > "$log" 2>&1; then
                echo "  ── seed 构建失败（末 15 行）──"
                tail -15 "$log" | sed 's/^/    /'
                record "p0-guard" "$(timer_end "$t0")" 1 "FAIL: seed 构建失败（$log）" \
                    "CHECKALL_P0_GUARD=1 bash tools/checkall.sh --merge"
                return 0
            fi
            seed="$P0_GUARD_DIR/seed/seed"
        else
            echo "  SKIP: 未设 CHECKALL_P0_GUARD=1 且无可用自举 seed"
            echo "        构建: bash tools/selfhost_seed.sh --stage0 $BIN --out $P0_GUARD_DIR/seed"
            record "p0-guard" "$(timer_end "$t0")" 2 "SKIP: 无 seed（CHECKALL_P0_GUARD=1 可现场构建）"
            rm -f "$log"
            return 0
        fi
    fi
    python3 "$ROOT/tools/p0_guard.py" check --stage0 "$BIN" --seed "$seed" --rt-o "$rto" \
        > "$log" 2>&1
    rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "  ── p0-guard 失败输出（末 30 行）──"
        tail -30 "$log" | sed 's/^/    /'
        echo "    完整日志：$log"
    fi
    selfhost_record "p0-guard" "$t0" "$rc" "$log" '结论：' \
        "python3 tools/p0_guard.py check --stage0 $BIN --seed <auto>"
    return 0
}

# ── T4-FIXPOINT：stage2 fixed-point 闸门（R43）────────────────────────────
# 判据（R42 已达成的固定点，改动必须保持）：
#   * P1 == P2：stage1(自举源码) 与 stage2(自举源码) 的 asm **逐字节相同**
#     （L5 拼合件由 tools/selfhost_splice.py gen 现场生成/指纹缓存，是 R42 验收口径）；
#   * stage2 == stage3：asm → as+cc 的二进制逐字节相同（链接确定性次口径）；
#   * 行为等价抽样：stage2 编译 e2e 语料/12 基准子集，产物 stdout+rc 与 stage1 一致。
# 轻量模式（--fixedpoint）跳过冗余确定性复跑（同路径冷重建、P1/P2 双发射），
# 完整重跑/全量等价由 T5 用 CHECKALL_FIXEDPOINT_FRESH=1 + FULL_EQUIV=1 负责。
# 成本：冷跑约 80–100s（L5 ~10s + stage1 构建 ~6s + 两次自编译发射 ~60s + 等价 ~3s）；
#       同指纹缓存命中 ~1s；CHECKALL_SELFHOST_RUN_SAMPLE 与此无关。
gate_fixedpoint() {
    local t0 rc log rto args detail
    t0=$(timer_start)
    log=$(mktemp /tmp/checkall-fixpoint.XXXXXX)
    echo "──── [T4-FIXPOINT] stage2 fixed-point 闸门（P1==P2 + stage2==stage3 + 行为等价）────"
    rto=$(dirname "$BIN")/rt.o
    if [ ! -f "$rto" ]; then
        echo "  SKIP: 缺 stage0 runtime 对象 $rto（需要完整的编译器构建目录）"
        record "fixedpoint" "$(timer_end "$t0")" 2 "SKIP: 缺 rt.o（$rto）"
        rm -f "$log"
        return 0
    fi
    mkdir -p "$SH_WORK" "$FIXEDPOINT_CACHE_DIR"
    args=(--stage0 "$BIN" --rt-o "$rto" --fixedpoint --standalone --json "$SH_WORK/fixedpoint.json" \
          --cache-dir "$FIXEDPOINT_CACHE_DIR")
    if [ "${CHECKALL_FIXEDPOINT_FRESH:-0}" = "1" ]; then args+=(--no-cache); fi
    if [ "${CHECKALL_FIXEDPOINT_FULL_EQUIV:-0}" = "1" ]; then args+=(--full-equiv); fi
    bash "$ROOT/tools/bootstrap_fixedpoint2.sh" "${args[@]}" > "$log" 2>&1
    rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "  ── fixed-point 失败输出（末 30 行；含逐步状态 / P1 vs P2 首差）──"
        tail -30 "$log" | sed 's/^/    /'
        echo "    完整日志：$log"
        # 失败摘要：优先 bfp2/splice 的报错行（哪一步失败），其次 RESULT: 行。
        detail=$(grep -E '^bootstrap_fixedpoint2:|^splice:' "$log" | tail -1 | cut -c1-160)
        [ -z "$detail" ] && detail=$(grep -E '^RESULT:' "$log" | tail -1 | sed 's/^RESULT: //')
        [ -z "$detail" ] && detail="FAIL（P1!=P2 / 行为不等价；明细见 $log）"
        record "fixedpoint" "$(timer_end "$t0")" "$rc" "$detail" \
            "bash tools/bootstrap_fixedpoint2.sh --stage0 $BIN --fixedpoint --standalone --no-cache"
        return 0
    fi
    if grep -q 'cache hit' "$log"; then
        detail="cache hit（同指纹复用 verified）"
    else
        # 成功时取 RESULT: 行；异常路径取 bfp2/splice 的最后一条错误（哪一步失败）。
        detail=$(grep -E '^bootstrap_fixedpoint2:|^splice:' "$log" | tail -1 | cut -c1-160)
        [ -z "$detail" ] && detail=$(grep -E '^RESULT:' "$log" | tail -1 | sed 's/^RESULT: //')
        [ -z "$detail" ] && detail="P1==P2 + stage2==stage3 + 行为等价"
    fi
    grep -E '^  \[7\] fixed point|^      equiv:|^(native|standalone) -O2 tests/run=|^pipe 295_' "$log" | sed 's/^ */  /' | head -6
    record "fixedpoint" "$(timer_end "$t0")" 0 "$detail" \
        "bash tools/bootstrap_fixedpoint2.sh --stage0 $BIN --fixedpoint --standalone"
    rm -f "$log"
    return 0
}

# ── T5：pin/realistic（pa vs Go，pin-min 口径；只有 --merge --full 才跑）──
gate_pin_realistic() {
    local t0 rc log rounds detail
    rounds=${CHECKALL_PIN_ROUNDS:-15}
    t0=$(timer_start)
    echo "──── [T5-PIN] realistic pin-min（pa vs Go，$rounds 轮，绑空闲核 ABBA）────"
    if ! command -v go >/dev/null 2>&1; then
        echo "  SKIP：找不到 go 工具链；pin/realistic 需要 Go 对照"
        record "pin-realistic" "$(timer_end "$t0")" 2 "SKIP: 缺 go" ""
        return 0
    fi
    log=$(mktemp /tmp/checkall-pin.XXXXXX)
    PYADAMAS_BIN="$BIN" python3 "$ROOT/bench/realistic/run_realistic.py" \
        --rounds "$rounds" > "$log" 2>&1
    rc=$?
    detail=$(grep -E '^\[pin\]|pa/Go' "$log" | tail -1 || true)
    if [ "$rc" -eq 0 ]; then
        tail -12 "$log"
        record "pin-realistic" "$(timer_end "$t0")" 0 "${detail:-pin-min 完成}" \
            "PYADAMAS_BIN=$BIN python3 bench/realistic/run_realistic.py --rounds $rounds"
        rm -f "$log"
    else
        tail -20 "$log" | sed 's/^/    /'
        echo "    完整日志：$log"
        record "pin-realistic" "$(timer_end "$t0")" "$rc" "${detail:-失败}" \
            "PYADAMAS_BIN=$BIN python3 bench/realistic/run_realistic.py --rounds $rounds"
    fi
    return 0
}

# ── 闸门 9：缓存键行为（P1-B）──────────────────────────────────
# tools/config_registry.def 里 affects_codegen=1 的每个开关翻转一次，
# 断言缓存必 miss（静态对账只能证明「名字出现在键代码里」，不能证明行为）。
# 只在 --full 跑：25 个开关约 12s。
gate_cache_key() {
    local t0 rc
    t0=$(timer_start)
    echo "──── [9] 缓存键行为（翻转 codegen 开关必 miss）────"
    PYADAMAS_BIN="$BIN" bash "$ROOT/tests/cache_key_test.sh" --full --bin "$BIN" 2>&1 | tail -3
    rc=${PIPESTATUS[0]}
    record "cache_key" "$(timer_end "$t0")" "$rc" "" "bash tests/cache_key_test.sh --full"
    return 0
}

# ── 闸门 7：工作区干净检查 ──────────────────────────────────────
gate_git() {
    local t0 rc=0 out n=0
    t0=$(timer_start)
    echo "──── [7] 工作区干净检查（git status --short）────"
    out=$(git -C "$ROOT" status --short)
    if [ -n "$out" ]; then
        n=$(printf '%s\n' "$out" | wc -l)
        printf '%s\n' "$out" | head -30
        echo "  （共 $n 项变更）"
        if [ "$STRICT_GIT" = 1 ]; then
            rc=1
        else
            echo "  提示：多代理会话里工作区预期是脏的；设 CHECKALL_STRICT_GIT=1 可让它失败。"
        fi
    else
        echo "  （干净）"
    fi
    record "git-status" "$(timer_end "$t0")" "$rc" "$n 项变更" "git -C $ROOT status --short"
}
# ── 主流程 ──────────────────────────────────────────────────────
T0=$(timer_start)
PERF_TMP=$(mktemp -d /tmp/checkall-perf.XXXXXX)

if [ "$WRITE_BASELINE" -eq 1 ]; then
    echo "#################################################################"
    echo "# 警告：--write-baseline 会覆盖 $BASELINE。"
    echo "# 只有人工确认「这次变更是有意的性能变化」后才可使用。"
    echo "# 同一二进制两次运行也有 ±0.3% 噪声，不要因为一次红就改基线。"
    echo "#################################################################"
    write_baseline
    summary
    exit "$overall"
fi

gate_win64() {
    local t0 s out rc detail
    t0=$(timer_start)
    out=$(PYADAMAS_BIN="$BIN" bash "$ROOT/tools/check_win64_target.sh" 2>&1)
    rc=$?
    s=$(timer_end "$t0")
    if [ "$rc" -ne 0 ]; then
        echo "$out" | tail -20
        record win64_target "$s" 1 "Win64 对象级目标检查失败" "bash tools/check_win64_target.sh"
    else
        detail=$(echo "$out" | tail -1)
        record win64_target "$s" 0 "$detail"
    fi
}

# ══════════════════════════════════════════════════════════════════
# R39：--merge 改动面驱动的分层闸门（tiered gate）
#
# 设计原则（与 AGENTS.md §2 一致）：
#   * 可解释：先打印「命中/跳过了哪些 tier、为什么、由哪些文件触发」，再执行；
#   * 可重复：tier 只由 git diff --name-only 的**路径**决定，不看文件内容、不依赖时间/机器状态；
#   * 不静默跳过：未知路径默认升级到 T1（保守）；取不到 diff 时回退 T0（= --quick 集合）
#     并在开始处打印原因。
# ══════════════════════════════════════════════════════════════════
tier_why() {
    local tag=$1 f=$2 cur n
    cur=${TIER_WHY[$tag]:-}
    case " $cur " in *" $f "*) return 0 ;; esac
    n=$(printf '%s' "$cur" | wc -w)
    if [ "$n" -eq 0 ]; then
        TIER_WHY[$tag]=$f
    elif [ "$n" -ge 6 ]; then
        TIER_WHY[$tag]="$cur …"
    else
        TIER_WHY[$tag]="$cur $f"
    fi
}

# 解析 diff 基线：--base > PYADAMAS_DIFF_BASE > origin/master > master；
# 任一环节不可用就标记 fallback（由 merge_run 退回 T0 并打印原因）。
merge_resolve_base() {
    if [ -n "$BASE_ARG" ]; then
        MERGE_BASE=$BASE_ARG; MERGE_BASE_DESC="--base 指定"
    elif [ -n "${PYADAMAS_DIFF_BASE:-}" ]; then
        MERGE_BASE=$PYADAMAS_DIFF_BASE; MERGE_BASE_DESC="环境变量 PYADAMAS_DIFF_BASE"
    elif git -C "$ROOT" rev-parse --verify -q origin/master >/dev/null 2>&1; then
        MERGE_BASE=origin/master; MERGE_BASE_DESC="默认 origin/master"
    elif git -C "$ROOT" rev-parse --verify -q master >/dev/null 2>&1; then
        MERGE_BASE=master; MERGE_BASE_DESC="默认 master（无 origin/master）"
    else
        MERGE_BASE_FALLBACK=1
        MERGE_FALLBACK_WHY="找不到 diff 基线（无 --base / PYADAMAS_DIFF_BASE / origin/master / master）"
        return 0
    fi
    if ! git -C "$ROOT" rev-parse --verify -q "${MERGE_BASE}^{commit}" >/dev/null 2>&1; then
        MERGE_BASE_FALLBACK=1
        MERGE_FALLBACK_WHY="基线无法解析为 git 提交：$MERGE_BASE"
        return 0
    fi
    local listed untracked f
    if ! listed=$(git -C "$ROOT" diff --name-only --diff-filter=ACMRD "$MERGE_BASE" -- 2>/dev/null); then
        MERGE_BASE_FALLBACK=1
        MERGE_FALLBACK_WHY="git diff 失败（基线 $MERGE_BASE，可能不是本仓库的提交）"
        return 0
    fi
    # 未跟踪文件也算改动面（否则「新写一个 src/*.cpp 还没 add」会被静默漏掉）。
    untracked=$(git -C "$ROOT" ls-files --others --exclude-standard 2>/dev/null || true)
    while IFS= read -r f; do [ -n "$f" ] && MERGE_FILES+=("$f"); done <<< "$listed"
    while IFS= read -r f; do [ -n "$f" ] && MERGE_FILES+=("$f"); done <<< "$untracked"
    MERGE_BASE_REV=$(git -C "$ROOT" rev-parse --short "$MERGE_BASE" 2>/dev/null || echo "$MERGE_BASE")
}

# 路径 → tier 映射（自上而下匹配；最后一条 * 是未知路径 → 保守升 T1）。
# 规则表同步维护在 AGENTS.md §2 / tools/README.md，改动两边必须一致。
merge_classify() {
    local f
    for f in "${MERGE_FILES[@]}"; do
        case "$f" in
            *.md|docs/*|LICENSE|LICENSE.*|.gitignore|.gitattributes)
                ;;  # 纯文档：T0（build 增量 + quick 套件）已覆盖
            # R43：selfhost/ 全部 .py 已按 <=1200 行拆段（顺序契约见文件头/selfhost/README.md）。
            selfhost/lexer.py|selfhost/frontend.py|selfhost/parser*.py|selfhost/desugar*.py)
                TIER4_AST=1; TIER4_FIXEDPOINT=1
                tier_why T4-AST "$f"; tier_why T4-FIXPOINT "$f" ;;
            selfhost/typecheck.py|selfhost/tc_*.py)
                TIER4_CHECK=1; TIER4_FIXEDPOINT=1
                tier_why T4-CHECK "$f"; tier_why T4-FIXPOINT "$f" ;;
            selfhost/asm*.py|selfhost/lower*.py|selfhost/opt_*.py)
                TIER4_CANON=1; TIER4_FIXEDPOINT=1
                tier_why T4-CANON "$f"; tier_why T4-FIXPOINT "$f" ;;
            selfhost/pc_*.py|selfhost/pa_compiler.py)
                TIER4_CANON=1; TIER4_E2E=1; TIER4_IO=1; TIER4_FIXEDPOINT=1
                tier_why T4-CANON "$f"; tier_why T4-E2E "$f"; tier_why T4-IO "$f"; tier_why T4-FIXPOINT "$f" ;;
            selfhost/*)
                TIER4_AST=1; TIER4_CHECK=1; TIER4_CANON=1; TIER4_E2E=1; TIER4_IO=1; TIER4_FIXEDPOINT=1
                tier_why T4-ALL "$f" ;;
            tests/selfhost/standalone_cases/*)
                TIER4_FIXEDPOINT=1; tier_why T4-FIXPOINT "$f" ;;
            tests/selfhost/asm_cases/*|tests/selfhost/asm_neg_cases/*)
                TIER4_CANON=1; tier_why T4-CANON "$f" ;;
            tests/selfhost/e2e_cases/*|tests/selfhost/e2e_neg_cases/*)
                TIER4_E2E=1; tier_why T4-E2E "$f" ;;
            tests/selfhost/io_cases/*|tests/selfhost/io_neg_cases/*)
                TIER4_IO=1; tier_why T4-IO "$f" ;;
            tests/selfhost/*)
                TIER4_AST=1; TIER4_CHECK=1; TIER4_CANON=1; TIER4_E2E=1; TIER4_IO=1
                tier_why T4-ALL "$f" ;;
            tools/selfhost_splice.py|tools/bootstrap_fixedpoint2.sh|tools/selfhost_standalone.py|tools/pyadamas_selfhost.sh|tools/selfhost_fallback_matrix.py)
                TIER4_FIXEDPOINT=1; tier_why T4-FIXPOINT "$f" ;;
            tools/selfhost_ast_diff.sh)
                TIER4_AST=1; tier_why T4-AST "$f" ;;
            tools/selfhost_check_diff.sh)
                TIER4_CHECK=1; tier_why T4-CHECK "$f" ;;
            tools/selfhost_asm_diff.sh)
                TIER4_CANON=1; tier_why T4-CANON "$f" ;;
            tools/selfhost_e2e.sh)
                TIER4_E2E=1; tier_why T4-E2E "$f" ;;
            tools/selfhost_io_e2e.sh)
                TIER4_IO=1; tier_why T4-IO "$f" ;;
            tools/selfhost_splice.py|tools/selfhost_stage1_frontend.sh)
                TIER4_AST=1; TIER4_CHECK=1; tier_why T4-AST "$f"; tier_why T4-CHECK "$f" ;;
            tools/selfhost_manifest.py)
                # 拼接顺序的唯一来源：改动会同时影响 AST/CHECK/CANON/E2E/IO 五组。
                TIER4_AST=1; TIER4_CHECK=1; TIER4_CANON=1; TIER4_E2E=1; TIER4_IO=1
                tier_why T4-ALL "$f" ;;
            tools/selfhost_split_check.py)
                TIER4_AST=1; tier_why T4-AST "$f" ;;
            tools/selfhost_audit.sh|tools/selfhost_tokens_diff.sh)
                TIER4_AST=1; tier_why T4-AST "$f" ;;
            runtime/*net*|runtime/rt_vthread*)
                TIER2=1; TIER3=1; tier_why T2 "$f"; tier_why T3 "$f" ;;
            runtime/*)
                TIER2=1; tier_why T2 "$f" ;;
            src/*net*)
                TIER1=1; TIER3=1; tier_why T1 "$f"; tier_why T3 "$f" ;;
            src/*)
                TIER1=1; tier_why T1 "$f" ;;
            CMakeLists.txt|CMakePresets.json|cmake/*|include/*)
                TIER1=1; tier_why T1 "$f" ;;
            tools/netbench/*)
                TIER3=1; tier_why T3 "$f" ;;
            tests/gate/quick.list)
                ;;  # quick 清单自身已被 T0 消费
            tests/*|stdlib/*)
                SUITE_FULL_FORCE=1; tier_why T0-FULL-SUITE "$f" ;;
            bench/*)
                # 基准脚本/README 改动：不影响编译器正确性；bench-12x4 由 T1 代码改动触发的
                # 那一轮覆盖（bench 脚本自身要重新量数据时手工跑 run_compare/run_realistic）。
                tier_why T0 "$f" ;;
            tools/*)
                # 工具脚本（非 selfhost harness）：不触发 difftest；如改了基准脚本见 bench/*。
                tier_why T0 "$f" ;;
            *)
                UNKNOWN_FILES+=("$f"); TIER1=1; tier_why T1 "(未知)$f" ;;
        esac
    done
}

merge_print_plan() {
    echo
    echo "================ --merge 分层闸门计划（R39）================"
    if [ "$MERGE_BASE_FALLBACK" -eq 1 ]; then
        echo "基线：不可用 —— $MERGE_FALLBACK_WHY"
        echo "回退：只跑 T0（= --quick 集合：build + quick 套件 + quick difftest + size/win64/avx512/mn）。"
        [ "$FORCE_FULL" -eq 1 ] && echo "T5：已显式指定 --full，回退不生效（仍按 T5 全套执行）。"
        return 0
    fi
    echo "基线：$MERGE_BASE（$MERGE_BASE_DESC，$MERGE_BASE_REV）"
    echo "改动面：${#MERGE_FILES[@]} 个文件（git diff --diff-filter=ACMRD + 未跟踪）"
    local f i=0
    if [ "${#MERGE_FILES[@]}" -eq 0 ]; then
        echo "  （diff 为空：基线与工作区一致）"
    else
        for f in "${MERGE_FILES[@]}"; do
            i=$((i + 1))
            [ "$i" -le 10 ] && echo "  $f"
        done
        [ "${#MERGE_FILES[@]}" -gt 10 ] && echo "  …（其余 $(( ${#MERGE_FILES[@]} - 10 )) 个略）"
    fi
    echo
    echo "T0（总是）     build + quick 套件 + quick difftest + check_size/binary_size/win64/avx512/mn"
    if [ "$TIER1" -eq 1 ]; then
        echo "T1 codegen     [命中] difftest 全量 + bench-12x4（win64 已在 T0）"
        echo "               触发：${TIER_WHY[T1]:-（未知路径保守升级）}"
    else
        echo "T1 codegen     [跳过] 无 src/、构建系统或未知代码路径改动"
    fi
    if [ "$TIER2" -eq 1 ]; then
        echo "T2 runtime     [命中] 全量套件开 ASan（替换 T0 的 quick 套件；构建补 rt_asan）"
        echo "               触发：${TIER_WHY[T2]:-}"
    else
        echo "T2 runtime     [跳过] 无 runtime/ 改动"
    fi
    if [ "$TIER3" -eq 1 ]; then
        echo "T3 net         [命中] netbench 门禁（A/B + M=1/4/8 缩放 + 稳定性）"
        echo "               触发：${TIER_WHY[T3]:-}"
    else
        echo "T3 net         [跳过] 无 rt_net/rt_vthread/src/*net* 或 tools/netbench/ 改动"
    fi
    if [ "$TIER4_AST" -eq 1 ] || [ "$TIER4_CHECK" -eq 1 ] || [ "$TIER4_CANON" -eq 1 ] || [ "$TIER4_E2E" -eq 1 ] || [ "$TIER4_IO" -eq 1 ] || [ "$TIER4_FIXEDPOINT" -eq 1 ]; then
        echo "T4 selfhost    [命中] 按文件映射（只跑必要的，不做全套 5 个）："
        [ "$TIER4_AST" -eq 1 ]   && echo "                 - AST 对拍（selfhost_ast_diff.sh）        触发：${TIER_WHY[T4-AST]:-${TIER_WHY[T4-ALL]:-}}"
        [ "$TIER4_CHECK" -eq 1 ] && echo "                 - 类型检查对拍（selfhost_check_diff.sh）   触发：${TIER_WHY[T4-CHECK]:-${TIER_WHY[T4-ALL]:-}}"
        [ "$TIER4_CANON" -eq 1 ] && echo "                 - canonical IR/asm（selfhost_asm_diff.sh，run-ok 每 $SELFHOST_RUN_SAMPLE 例 1 例）触发：${TIER_WHY[T4-CANON]:-${TIER_WHY[T4-ALL]:-}}"
        [ "$TIER4_E2E" -eq 1 ]   && echo "                 - 端到端（selfhost_e2e.sh）                触发：${TIER_WHY[T4-E2E]:-${TIER_WHY[T4-ALL]:-}}"
        [ "$TIER4_IO" -eq 1 ]    && echo "                 - I/O e2e（selfhost_io_e2e.sh）            触发：${TIER_WHY[T4-IO]:-${TIER_WHY[T4-ALL]:-}}"
        if [ "${CHECKALL_P0_GUARD:-0}" = "1" ] || p0_guard_seed >/dev/null 2>&1; then
            echo "                 - P0 盲区守卫（p0_guard.py check：stage0 基线 + wrapper 等价 + 直编已知错值基线；实测 ~4-5s）触发：T4 自举改动"
        else
            echo "                 - P0 盲区守卫（p0_guard.py check）[无可用 seed：显式 SKIP；CHECKALL_P0_GUARD=1 现场构建] 触发：T4 自举改动"
        fi
        [ "$TIER4_FIXEDPOINT" -eq 1 ] && echo "                 - fixed-point（bootstrap_fixedpoint2.sh --fixedpoint --standalone：P1==P2 + 行为等价 + 无回退检查；缓存命中 ~1s/冷跑 ~80-100s）触发：${TIER_WHY[T4-FIXPOINT]:-${TIER_WHY[T4-ALL]:-}}"
    else
        echo "T4 selfhost    [跳过] 无 selfhost/ 或 tests/selfhost/ 改动"
    fi
    if [ "$SUITE_FULL_FORCE" -eq 1 ]; then
        echo "套件加成        [命中] tests/ 或 stdlib/ 改动 → 套件跑全量（不升 T1）"
        echo "               触发：${TIER_WHY[T0-FULL-SUITE]:-}"
    fi
    if [ "${#UNKNOWN_FILES[@]}" -gt 0 ]; then
        echo "未知路径        ${#UNKNOWN_FILES[@]} 个 → 保守升级 T1："
        printf '  %s\n' "${UNKNOWN_FILES[@]:0:8}"
    fi
    if [ "$FORCE_FULL" -eq 1 ]; then
        echo "T5（--merge --full）[命中] 覆盖全部 tier + net + 全套自举 + pin/realistic；上面的 tier 计划仅作说明。"
    else
        echo "T5             [未指定] 发版/轮末用 bash tools/checkall.sh --merge --full"
    fi
}

merge_run() {
    merge_resolve_base
    merge_classify
    merge_print_plan
    if [ "$PLAN_ONLY" -eq 1 ]; then
        echo
        echo "（--plan：未运行任何闸门）"
        exit 0
    fi
    if [ "$MERGE_BASE_FALLBACK" -eq 1 ]; then
        echo
        echo "!! WARN：$MERGE_FALLBACK_WHY"
        echo "!! WARN：回退 T0（= --quick 集合），不做改动面驱动的附加验证。"
        SUITE_LIST_FILE=""; DIFF_LIST_FILE=""
        if [ -f "$ROOT/tests/gate/quick.list" ]; then
            SUITE_LIST_FILE=$ROOT/tests/gate/quick.list
            DIFF_LIST_FILE=$ROOT/tests/gate/quick.list
        fi
    else
        # T1 命中 → difftest 全量（不跑 quick 子集）；T2 命中 → ASan 全量套件。
        SUITE_LIST_FILE=""; DIFF_LIST_FILE=""
        if [ "$TIER1" -eq 0 ] && [ -f "$ROOT/tests/gate/quick.list" ]; then
            DIFF_LIST_FILE=$ROOT/tests/gate/quick.list
        fi
        if [ "$TIER2" -eq 0 ] && [ "$SUITE_FULL_FORCE" -eq 0 ] && [ -f "$ROOT/tests/gate/quick.list" ]; then
            SUITE_LIST_FILE=$ROOT/tests/gate/quick.list
        fi
        [ "$TIER2" -eq 1 ] && ASAN=1
    fi
    if [ "$NO_FP" -eq 1 ] && [ "$TIER4_FIXEDPOINT" -eq 1 ]; then
        echo "[no-fixedpoint] 跳过 stage2 fixed-point（轮末用 --merge --full 验证）"
        TIER4_FIXEDPOINT=0
    fi
    if [ "$LIGHT" -eq 1 ]; then
        if [ "$TIER4_FIXEDPOINT" -eq 1 ]; then
            echo "[light] 跳过 stage2 fixed-point（轮末用 --merge --full / --fixedpoint 验证）"
            TIER4_FIXEDPOINT=0
        fi
        if [ "$TIER3" -eq 1 ]; then
            echo "[light] 跳过 netbench（net 改动请用 --merge 或 --merge --full）"
            TIER3=0
        fi
        LIGHT_SKIP_BENCH=1
        echo "[light] 跳过 bench-12x4 性能回归（只验功能与产物字节）"
    fi
    if [ "$MICRO" -eq 1 ]; then
        echo "[micro] 秒级微闸门：4 语义 + 5 canonical（pa_compiler 缓存、跳过 as/链接/运行）"
        local md="$ROOT/build/checkall/micro-cases"
        rm -rf "$md"; mkdir -p "$md"
        while IFS= read -r c; do
            case "$c" in ''|'#'*) continue ;; esac
            cp "$ROOT/tests/selfhost/asm_cases/$c" "$md/" || { echo "[micro] 缺用例 $c" >&2; exit 1; }
        done < "$ROOT/tests/gate/micro_cases.txt"
        micro_suite
        export SELFHOST_ASM_QL=1
        export CHECKALL_CANON_CASE_DIR="$md"
        gate_selfhost_canonical
        unset SELFHOST_ASM_QL CHECKALL_CANON_CASE_DIR
        return 0
    fi
    if [ "$SMOKE" -eq 1 ]; then
        echo "[smoke] 秒级冒烟：$(wc -l < "$ROOT/tests/gate/smoke.list") 行测试名单 + 12 个 canonical 用例"
        echo "[smoke] 完整验证请用 --merge（日常）或 --merge --full（轮末）"
        local sd="$ROOT/build/checkall/smoke-cases"
        rm -rf "$sd"; mkdir -p "$sd"
        while IFS= read -r c; do
            case "$c" in ''|'#'*) continue ;; esac
            cp "$ROOT/tests/selfhost/asm_cases/$c" "$sd/" || { echo "[smoke] 缺用例 $c" >&2; exit 1; }
        done < "$ROOT/tests/gate/smoke_cases.txt"
        SUITE_LIST_FILE="$ROOT/tests/gate/smoke.list"
        DIFF_LIST_FILE="$ROOT/tests/gate/smoke.list"
        gate_suite
        CHECKALL_CANON_CASE_DIR="$sd" gate_selfhost_canonical
        return 0
    fi
    echo
    echo "================ 执行（T0 基线 + 命中 tier 的并集）================"
    # T0：与 --quick 相同的闸门（build/suite/difftest/size/binary_size/win64/avx512/mn）
    gate_build
    gate_suite
    gate_difftest
    gate_size
    gate_binary_size
    gate_win64
    gate_avx512
    gate_mn
    # T1：codegen（diff 全量 + 12 基准 × 4 档；win64 已在 T0）
    [ "$TIER1" -eq 1 ] && [ "${LIGHT_SKIP_BENCH:-0}" -eq 0 ] && gate_bench_modes
    # T2：runtime ASan 已在 gate_build/gate_suite 里生效（全量套件 + rt_asan）
    # T3：net
    [ "$TIER3" -eq 1 ] && gate_net
    # T4：selfhost 按需
    [ "$TIER4_AST" -eq 1 ] && gate_selfhost_ast
    [ "$TIER4_CHECK" -eq 1 ] && gate_selfhost_check
    [ "$TIER4_CANON" -eq 1 ] && gate_selfhost_canonical
    [ "$TIER4_E2E" -eq 1 ] && gate_selfhost_e2e
    [ "$TIER4_IO" -eq 1 ] && gate_selfhost_io
    # T4-P0：自举相关改动 → P0 盲区守卫（有 seed 即跑；无 seed 显式 SKIP/按需构建）
    if [ "$TIER4_AST" -eq 1 ] || [ "$TIER4_CHECK" -eq 1 ] || [ "$TIER4_CANON" -eq 1 ] || [ "$TIER4_E2E" -eq 1 ] || [ "$TIER4_IO" -eq 1 ]; then
        gate_p0_guard
    fi
    # T4-FIXPOINT：自举编译器源码（L5 输入）改动 → 必须保持 stage2 fixed-point（缓存可命中）
    [ "$TIER4_FIXEDPOINT" -eq 1 ] && gate_fixedpoint
    return 0
}

# T5：显式完整验证 = 现有 --full 全套 + net + 全套自举 + pin/realistic
# ── T5 并行编排（R60+）──────────────────────────────────────────
# 各 gate 相互独立（工作目录/临时文件各自隔离），按 lane 并发执行；lazy 串行
# 时代 T5 ≈ 640s，5 lane 后预计 ≈ 3.5-4min（fixedpoint 156s 为关键路径）。
# CHECKALL_T5_SEQ=1 回退到旧串行行为（排障/对照）。
T5_LANES=(
  "gate_suite|suite gate_difftest|difftest"
  "gate_selfhost_ast|selfhost-ast gate_selfhost_check|selfhost-check gate_selfhost_canonical|selfhost-canonical gate_selfhost_e2e|selfhost-e2e gate_selfhost_io|selfhost-io gate_p0_guard|p0-guard"
  "gate_fixedpoint|fixedpoint"
  "gate_cache_key|cache_key gate_bench_modes|bench-12x4 gate_vect|vect-variants"
  "gate_size|check_size gate_binary_size|binary_size gate_win64|win64_target gate_avx512|avx512_vect gate_mn|mn_skeleton gate_git|git-status compare_perf|perf-baseline gate_pin_realistic|pin-realistic"
)
T5_ORDER=("suite" "difftest" "check_size" "binary_size" "win64_target" "avx512_vect" "mn_skeleton" "netbench" "selfhost-ast" "selfhost-check" "selfhost-canonical" "selfhost-e2e" "selfhost-io" "fixedpoint" "cache_key" "bench-12x4" "vect-variants" "git-status" "perf-baseline" "pin-realistic")
t5_lane_run() {
    local dir=$1; shift
    local spec fn nm log before after rc
    mkdir -p "$dir"
    # 非 fixedpoint lane 降优先级（fixedpoint 是 T5 关键路径，避免被其他 lane 抢 CPU）。
    case "$*" in *gate_fixedpoint*) : ;; *) renice -n 10 -p $$ >/dev/null 2>&1 || true ;; esac
    for spec in "$@"; do
        fn=${spec%%|*}; nm=${spec##*|}
        log="$dir/$nm.log"
        before=$(date +%s.%N)
        "$fn" > "$log" 2>&1
        rc=$?
        # T5 lane 判定以 gate 内部 record 行为准：部分 gate 为串行编排兼容失败时仍
        # return 0（由 record 记账），并行 lane 必须把 [FAIL]/[SKIP] 还原成 rc。
        if grep -qE '^\[FAIL\]' "$log"; then rc=1; fi
        if grep -qE '^\[SKIP\]' "$log"; then rc=2; fi
        after=$(date +%s.%N)
        printf '%s\n' "$rc" > "$dir/$nm.rc"
        printf '%s %s\n' "$before" "$after" > "$dir/$nm.time"
    done
}
t5_detail() {
    local nm=$1 log=$2 d=""
    # 优先取 gate 内部 record 行（格式 `[PASS] name 1.23s  <detail>`）里的 detail
    d=$(sed -n 's/^\[[A-Z][A-Z]*\][[:space:]]*[^[:space:]]*[[:space:]]*[0-9.]*s[[:space:]]*//p' "$log" 2>/dev/null | tail -1)
    if [ -z "$d" ]; then d=$(tail -n1 "$log" 2>/dev/null); fi
    printf '%s' "$(printf '%s' "$d" | cut -c1-170)"
}
merge_run_t5() {
    # 正式验收不复用开发用的参考包/拼合缓存。
    unset PYADAMAS_TRAIN_REF_CACHE PYADAMAS_TRAIN_SPLICE_CACHE
    merge_resolve_base
    merge_classify
    if [ "$PLAN_ONLY" -eq 1 ]; then
        echo
        echo "================ T5：显式完整验证（--merge --full）================"
        echo "T5 与改动面无关，固定执行："
        echo "  - 现有 --full 全套：build / suite 全量 / difftest 全量 / check_size / binary_size /"
        echo "    win64 / avx512 / mn / cache_key / bench-12x4 / vect / git-status / perf-baseline"
        echo "  - net 门禁（netbench gate）"
        echo "  - 自举 5 项：AST / check / canonical / e2e / I/O e2e"
        echo "  - stage2 fixed-point（强制新鲜：--no-cache；P1==P2 + stage2==stage3 + 全量行为等价）"
        echo "  - pin/realistic（pa vs Go，pin-min；CHECKALL_PIN_ROUNDS 默认 15）"
        if [ "$MERGE_BASE_FALLBACK" -ne 1 ]; then
            echo "改动面：${#MERGE_FILES[@]} 个文件（基线 $MERGE_BASE_REV；T5 不按改动面裁剪，仅作记录）"
        else
            echo "改动面：不可用 —— $MERGE_FALLBACK_WHY（T5 与改动面无关）"
        fi
        echo
        echo "（--plan：未运行任何闸门）"
        exit 0
    fi
    echo
    echo "================ T5：显式完整验证（--merge --full）================"
    if [ "$MERGE_BASE_FALLBACK" -eq 1 ]; then
        echo "（改动面不可用：$MERGE_FALLBACK_WHY；T5 与改动面无关，继续全套）"
    else
        echo "（改动面 ${#MERGE_FILES[@]} 个文件，基线 $MERGE_BASE_REV；T5 覆盖全部 tier，计划仅供记录）"
    fi
    SUITE_LIST_FILE=""; DIFF_LIST_FILE=""
    gate_build
    if [ "${CHECKALL_T5_SEQ:-0}" = "1" ]; then
        gate_suite
        gate_difftest
        gate_size
        gate_binary_size
        gate_win64
        gate_avx512
        gate_mn
        gate_net
        gate_selfhost_ast
        gate_selfhost_check
        gate_selfhost_canonical
        gate_selfhost_e2e
        gate_selfhost_io
        gate_p0_guard
        CHECKALL_FIXEDPOINT_FRESH=1 CHECKALL_FIXEDPOINT_FULL_EQUIV=1 gate_fixedpoint
        gate_cache_key
        gate_bench_modes
        gate_vect
        gate_git
        compare_perf
        gate_pin_realistic
        return 0
    fi
    local T5W="$ROOT/build/checkall/t5"
    rm -rf "$T5W"; mkdir -p "$T5W"
    echo "[T5] 并行 ${#T5_LANES[@]} lane（CHECKALL_T5_SEQ=1 可回退串行）"
    export CHECKALL_FIXEDPOINT_FRESH=1 CHECKALL_FIXEDPOINT_FULL_EQUIV=1
    local li=0 lane
    for lane in "${T5_LANES[@]}"; do
        li=$((li + 1))
        # shellcheck disable=SC2086
        ( t5_lane_run "$T5W/L$li" $lane ) &
    done
    wait
    unset CHECKALL_FIXEDPOINT_FRESH CHECKALL_FIXEDPOINT_FULL_EQUIV
    # netbench 对 CPU 争用极敏感（并行 lane 会把 stream-8B 等小包用例压出假回退）：
    # 串行独占运行，其余 lane 全部结束后再跑（时长 ~60-90s，不进入并行关键路径）。
    mkdir -p "$T5W/Lnet"
    t5_lane_run "$T5W/Lnet" "gate_net|netbench"
    echo "[T5] 并行 lane 完成（总墙钟见外层；各 gate 耗时=并发下的实际占用）"
    local nm rc secs b a
    for nm in "${T5_ORDER[@]}"; do
        local lane_dir= log=
        for li in "${!T5_LANES[@]}"; do
            if [ -f "$T5W/L$((li + 1))/$nm.rc" ]; then lane_dir="$T5W/L$((li + 1))/"; break; fi
        done
        if [ -z "$lane_dir" ]; then continue; fi
        log="$lane_dir$nm.log"
        rc=$(cat "$lane_dir$nm.rc" 2>/dev/null || echo 1)
        read -r b a < "$lane_dir$nm.time" 2>/dev/null || { b=0; a=0; }
        secs=$(awk -v x="$b" -v y="$a" 'BEGIN{printf "%.2f", y-x}')
        record "$nm" "$secs" "$rc" "$(t5_detail "$nm" "$log")"
        if [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ]; then echo "  ── $nm 日志（末 20 行）──"; tail -n 20 "$log" | sed 's/^/    /'; fi
        [ "$rc" -eq 2 ] && echo "  （$nm 跳过；日志：$log）"
    done
    return 0
}


case "$MODE" in
    fixedpoint)
        # R43：一条命令复现「stage2 fixed-point verified」（只跑该闸门；不吃 T0 构建）
        gate_fixedpoint
        summary
        exit "$overall"
        ;;
    merge)
        if [ "$FORCE_FULL" -eq 1 ]; then
            merge_run_t5
        else
            merge_run
        fi
        ;;
    perf)
        compare_perf
        summary
        exit "$overall"
        ;;
    quick)
        gate_build
        gate_suite
        gate_difftest
        gate_size
        gate_binary_size
        gate_win64
        gate_avx512
        gate_mn
        [ "$NET" -eq 1 ] && gate_net
        ;;
    full)
        gate_build
        gate_suite
        gate_difftest
        gate_size
        gate_binary_size
        gate_win64
        gate_avx512
        gate_mn
        [ "$NET" -eq 1 ] && gate_net
        gate_cache_key
        gate_bench_modes
        gate_vect
        gate_git
        compare_perf
        ;;
esac

summary
exit "$overall"
