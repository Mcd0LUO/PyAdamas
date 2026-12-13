#!/usr/bin/env bash
# nightly_t5.sh —— 夜间 T5 全闸门自动跑（R66 草案）
#
# 定位：只做「编排 + 留证 + 结果落盘」的薄包装，**不修改 tools/checkall.sh**，也不安装任何
# 定时任务（cron/systemd 示例见 docs/arch/154-r66-nightly-draft.md，启用需人工批准）。
#
# 默认跑一次完整 T5（等价 bash tools/checkall.sh --merge --full），日志/结果 JSON/失败证据
# 落在 build/nightly/；flock 保证同一 checkout 上同一时间只有一次运行。
#
# 用法：
#   bash tools/nightly_t5.sh --dry-run       # ★ 只打印计划（不建目录、不取锁、不跑闸门）
#   bash tools/nightly_t5.sh                 # 完整 T5（R65 口径 ~3-5 分钟；共享机负载高时更久）
#   bash tools/nightly_t5.sh --quick         # 冒烟：checkall --merge --smoke（~20-40s）
#   bash tools/nightly_t5.sh --wait          # 锁被占用时最多等 600s（默认 0 = 立即退出 75）
#   bash tools/nightly_t5.sh --wait=120 --base origin/master --jobs 16
#   bash tools/nightly_t5.sh --transfer /var/log/pyadamas   # 可选：rsync 本次产物到目标目录
#   bash tools/nightly_t5.sh --push          # 可选：执行 NIGHTLY_PUSH_CMD（默认不推送）
#
# 退出码：0=通过；1=有闸门失败；2=用法/环境错误；4=闸门通过但传输/推送失败；
#         75=锁被占用（定时任务可视为 skip，不算失败）。
#
# 常用环境变量：
#   NIGHTLY_DIR            产物根目录（默认 <repo>/build/nightly）
#   NIGHTLY_JOBS           checkall 并行度（默认 16；等价 checkall --jobs）
#   BUILD_JOBS             cmake 构建并行度（默认 8）
#   NIGHTLY_BASE           checkall diff 基线（默认 origin/master）
#   NIGHTLY_LOCK_WAIT      锁等待秒数（--wait 的默认值；0=非阻塞）
#   NIGHTLY_KEEP_DAYS      run-* 保留天数（默认 14；0=不清理）
#   NIGHTLY_TRANSFER       等价 --transfer
#   NIGHTLY_PUSH_CMD       --push 时执行的命令（默认空 = 不推送；示例见文档）
#   SUITE_BUILD_DIR        套件/difftest 构建目录（沿用 checkall 约定，默认 build/gfix）
#   PYADAMAS_BIN           编译器路径（默认 build/lead/pyadamas）
#
# 详细说明/判据/失败处理/定时任务启用方式：docs/arch/154-r66-nightly-draft.md
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd) || {
    echo "nightly_t5: 无法定位仓库根" >&2
    exit 2
}
cd "$ROOT" || exit 2

# ── 默认参数（全部可由环境变量覆盖）────────────────────────────────
MODE=t5                 # t5 | smoke
DRY_RUN=0
WAIT_SECS=${NIGHTLY_LOCK_WAIT:-0}
BASE=${NIGHTLY_BASE:-${PYADAMAS_DIFF_BASE:-origin/master}}
JOBS=${NIGHTLY_JOBS:-${PYADAMAS_TEST_JOBS:-16}}
BUILD_JOBS=${BUILD_JOBS:-8}
KEEP_DAYS=${NIGHTLY_KEEP_DAYS:-14}
NIGHTLY_DIR=${NIGHTLY_DIR:-$ROOT/build/nightly}
LOCK_FILE=${NIGHTLY_LOCK:-$NIGHTLY_DIR/nightly.lock}
TRANSFER=${NIGHTLY_TRANSFER:-}
DO_PUSH=0
PUSH_CMD=${NIGHTLY_PUSH_CMD:-}
BIN=${PYADAMAS_BIN:-$ROOT/build/lead/pyadamas}
SUITE_BUILD_DIR_REAL=${SUITE_BUILD_DIR:-$ROOT/build/gfix}
STRICT_GIT=${CHECKALL_STRICT_GIT:-0}
# R73：可选自举前端 lane（nightly_selfhost.sh：seed 构建 + 切换验收 + 回退矩阵趋势）。
SELFHOST_LANE=${NIGHTLY_SELFHOST:-0}
SELFHOST_LANE_QUICK=${NIGHTLY_SELFHOST_QUICK:-0}
SELFHOST_LANE_MATRIX=${NIGHTLY_SELFHOST_MATRIX:-1}
# R70：/tmp 常是 tmpfs（本机 36G），历史多轨临时件可累积写满（R69 曾 ENOSPC）；
# nightly 默认把 TMPDIR 固定到磁盘卷 build/tmp（NIGHTLY_TMPDIR 可覆盖）。
NIGHTLY_TMPDIR=${NIGHTLY_TMPDIR:-$ROOT/build/tmp}
mkdir -p "$NIGHTLY_TMPDIR" 2>/dev/null || true
if [ -d "$NIGHTLY_TMPDIR" ]; then export TMPDIR="$NIGHTLY_TMPDIR"; fi

# ── 小工具 ──────────────────────────────────────────────────────
iso_now() { date +%Y-%m-%dT%H:%M:%S%z; }
now_epoch() { date +%s; }
loadavg() { awk '{print $1" "$2" "$3}' /proc/loadavg 2>/dev/null || echo unknown; }
gitq() { git -C "$ROOT" "$@" 2>/dev/null || true; }

json_str() {
    local s=${1-}
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//$'\n'/\\n}
    s=${s//$'\r'/}
    s=${s//$'\t'/\\t}
    printf '%s' "$s"
}

json_int() {
    case ${1-} in ''|*[!0-9]*) printf '0' ;; *) printf '%s' "$1" ;; esac
}

num_or_zero() {
    case ${1-} in ''|*[!0-9.]*) printf '0' ;; *) printf '%s' "$1" ;; esac
}

# 汇总表的耗时是 mm:ss.ss（checkall 的 fmt_time 口径），转成秒
time_to_secs() {
    awk -v t="${1-}" 'BEGIN{n=split(t,a,":"); if(n==2) printf "%.2f", a[1]*60+a[2]; else printf "%.2f", t+0}'
}

relpath() {
    case "$1" in
        "$ROOT"/*) printf '%s' "${1#"$ROOT"/}" ;;
        *) printf '%s' "$1" ;;
    esac
}

usage() {
    cat <<'EOF'
用法: bash tools/nightly_t5.sh [选项]

  --dry-run          只打印本次计划（路径/命令/判据/预计时长），不建目录、不取锁、不跑闸门
  --quick            冒烟模式：bash tools/checkall.sh --merge --smoke（约 20-40s）
  --wait[=SEC]       锁被占用时最多等待 SEC 秒（默认 600；不带 --wait 时非阻塞）
  --base REV         checkall 的 diff 基线（默认 origin/master；T5 不按改动面裁剪，仅记录）
  --jobs N           checkall 并行度（默认 16）
  --transfer DEST    可选：本次 run 目录 rsync 到 DEST（远端目录需预先存在）
  --push             可选：执行 NIGHTLY_PUSH_CMD（默认不推送）
  -h|--help          打印本帮助

环境变量: NIGHTLY_DIR / NIGHTLY_JOBS / BUILD_JOBS / NIGHTLY_BASE / NIGHTLY_LOCK_WAIT /
          NIGHTLY_KEEP_DAYS / NIGHTLY_TRANSFER / NIGHTLY_PUSH_CMD / PYADAMAS_BIN /
          SUITE_BUILD_DIR / CHECKALL_STRICT_GIT（以及 checkall 自身的 CHECKALL_* 开关）
          NIGHTLY_SELFHOST=1（追加自举前端 lane；NIGHTLY_SELFHOST_QUICK=1 快速验收、
          NIGHTLY_SELFHOST_MATRIX=0 跳过回退矩阵）

退出码: 0=通过；1=有闸门失败；2=用法/环境错误；4=闸门通过但传输/推送失败；
        75=锁被占用（定时任务可当 skip，不算失败）。
产物:   build/nightly/run-<时间戳>/gate.log、result.json、failure/（失败时）、
        build/nightly/latest -> 最近一次 run。
文档:   docs/arch/154-r66-nightly-draft.md（判据、失败处理、cron/systemd 示例）
EOF
}

die_usage() {
    echo "nightly_t5: $*" >&2
    usage >&2
    exit 2
}

# ── 参数解析 ────────────────────────────────────────────────────
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1 ;;
        --quick|--smoke) MODE=smoke ;;
        --wait) WAIT_SECS=${NIGHTLY_LOCK_WAIT:-600} ;;
        --wait=*) WAIT_SECS=${1#*=} ;;
        --base) [ $# -ge 2 ] || die_usage "--base 需要一个参数"; shift; BASE=$1 ;;
        --base=*) BASE=${1#*=} ;;
        --jobs) [ $# -ge 2 ] || die_usage "--jobs 需要一个参数"; shift; JOBS=$1 ;;
        --jobs=*) JOBS=${1#*=} ;;
        --transfer) [ $# -ge 2 ] || die_usage "--transfer 需要一个参数"; shift; TRANSFER=$1 ;;
        --transfer=*) TRANSFER=${1#*=} ;;
        --push) DO_PUSH=1 ;;
        -h|--help) usage; exit 0 ;;
        *) die_usage "未知参数 $1" ;;
    esac
    shift
done

case "$WAIT_SECS" in ''|*[!0-9]*) die_usage "--wait/NIGHTLY_LOCK_WAIT 必须是非负整数" ;; esac
case "$JOBS" in ''|*[!0-9]*) die_usage "--jobs/NIGHTLY_JOBS 必须是正整数" ;; esac
[ "$JOBS" -ge 1 ] || die_usage "--jobs/NIGHTLY_JOBS 必须是正整数"
case "$BUILD_JOBS" in ''|*[!0-9]*) die_usage "BUILD_JOBS 必须是正整数" ;; esac
[ "$BUILD_JOBS" -ge 1 ] || die_usage "BUILD_JOBS 必须是正整数"
case "$KEEP_DAYS" in ''|*[!0-9]*) die_usage "NIGHTLY_KEEP_DAYS 必须是非负整数" ;; esac
case "$STRICT_GIT" in 0|1) ;; *) die_usage "CHECKALL_STRICT_GIT 只能是 0 或 1" ;; esac

[ -f "$ROOT/tools/checkall.sh" ] || die_usage "找不到 tools/checkall.sh（仓库根 $ROOT）"

# ── 运行信息快照（dry-run 与实际运行共用）──────────────────────────
START_ISO=$(iso_now)
START_EPOCH=$(now_epoch)
HOSTNAME=$(hostname 2>/dev/null || echo unknown)
NPROC=$(nproc 2>/dev/null || echo unknown)
LOAD_START=$(loadavg)
GIT_REV=$(gitq rev-parse HEAD); GIT_REV=${GIT_REV:-unknown}
GIT_SHORT=$(gitq rev-parse --short HEAD); GIT_SHORT=${GIT_SHORT:-unknown}
GIT_BRANCH=$(gitq rev-parse --abbrev-ref HEAD); GIT_BRANCH=${GIT_BRANCH:-unknown}
GIT_DIRTY=$(git -C "$ROOT" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
GIT_DIRTY=${GIT_DIRTY:-0}
BASE_REV=$(gitq rev-parse --verify --quiet "${BASE}^{commit}"); BASE_REV=${BASE_REV:-unknown}
CONFIGURED=0; [ -f "$ROOT/build/lead/CMakeCache.txt" ] && CONFIGURED=1
BIN_OK=0; [ -x "$BIN" ] && BIN_OK=1

if [ "$MODE" = smoke ]; then
    MODE_DESC="冒烟（--merge --smoke）"
    MODE_EST="约 20-40s（首次运行要加 configure/build 时间）"
    CHECKALL_ARGS=(--merge --smoke)
else
    MODE_DESC="T5（--merge --full）"
    MODE_EST="约 3-5 分钟（同机 R65 T5 实测 10:33；共享机负载高时更久）"
    CHECKALL_ARGS=(--merge --full)
fi
CHECKALL_ARGS+=(--jobs "$JOBS")
[ -n "$BASE" ] && CHECKALL_ARGS+=(--base "$BASE")
CMD_STR="bash tools/checkall.sh ${CHECKALL_ARGS[*]}"

# ── dry-run：只读计划，不产生任何副作用 ────────────────────────────
if [ "$DRY_RUN" -eq 1 ]; then
    plan_id=$(date +%Y%m%d-%H%M%S)
    plan_dir="$NIGHTLY_DIR/run-$plan_id"
    plan_dirty_desc="$GIT_DIRTY 个未提交变更"
    if [ "$GIT_DIRTY" -eq 0 ]; then plan_dirty_desc="干净"; fi
    bin_desc="存在（$BIN）"
    if [ "$BIN_OK" -eq 1 ] && [ "$CONFIGURED" -eq 0 ]; then
        bin_desc="存在（$BIN），但 build/lead 未配置 → 会先 cmake configure"
    elif [ "$BIN_OK" -eq 0 ] && [ "$CONFIGURED" -eq 1 ]; then
        bin_desc="缺失（$BIN）→ 会先 cmake --build build/lead -j$BUILD_JOBS"
    elif [ "$BIN_OK" -eq 0 ] && [ "$CONFIGURED" -eq 0 ]; then
        bin_desc="缺失且 build/lead 未配置（$BIN）→ 会先 cmake configure + build"
    fi
    deliver_desc="关闭（默认不传输、不推送）"
    if [ -n "$TRANSFER" ] || [ "$DO_PUSH" -eq 1 ]; then
        deliver_desc=""
        [ -n "$TRANSFER" ] && deliver_desc="rsync 到 $TRANSFER"
        if [ "$DO_PUSH" -eq 1 ]; then
            deliver_desc="${deliver_desc:+$deliver_desc + }push（NIGHTLY_PUSH_CMD）"
        fi
    fi
    cat <<EOF
nightly_t5: DRY-RUN（只打印计划：不建目录、不取锁、不跑闸门）
  模式          : $MODE_DESC
  计划命令      : $CMD_STR
  仓库根        : $ROOT
  git           : ${GIT_SHORT}（${GIT_BRANCH}，工作区 $plan_dirty_desc）
  基线          : ${BASE}（${BASE_REV}）
  编译器        : ${BIN}（$bin_desc）
  套件构建目录  : ${SUITE_BUILD_DIR_REAL}
  运行目录      : $(relpath "$plan_dir")/
  日志          : $(relpath "$plan_dir")/gate.log
  结果 JSON     : $(relpath "$plan_dir")/result.json
  互斥锁        : $(relpath "$LOCK_FILE")（flock；等待 ${WAIT_SECS}s，超时退出 75）
  失败证据      : 复制 build/checkall/t5/ 与日志里引用的 /tmp/checkall-* 到 run 目录 failure/
  传输/推送     : $deliver_desc
  保留策略      : 清理 ${KEEP_DAYS} 天前的 run-*（0=不清理；成功/失败都按此保留）
  并行度        : jobs=$JOBS，build_jobs=$BUILD_JOBS
  自举 lane     : $([ "$SELFHOST_LANE" -eq 1 ] && echo "开（nightly_selfhost.sh；quick=$SELFHOST_LANE_QUICK matrix=$SELFHOST_LANE_MATRIX）" || echo "关（NIGHTLY_SELFHOST=1 开启）")
  临时目录      : ${TMPDIR:-（未设置）}（避免 /tmp tmpfs 写满；NIGHTLY_TMPDIR 可覆盖）
  预计时长      : $MODE_EST
  判据          : checkall 退出码 0 → PASS；非 0 → FAIL/ERROR（SKIP 不算失败，见 result.json）
（dry-run 结束：未创建目录、未获取锁、未运行任何闸门）
EOF
    exit 0
fi

# ── 目录 / 锁 / run 目录 ─────────────────────────────────────────
mkdir -p "$NIGHTLY_DIR" || { echo "nightly_t5: 无法创建 $NIGHTLY_DIR" >&2; exit 2; }
exec 9>"$LOCK_FILE" || { echo "nightly_t5: 无法打开锁文件 $LOCK_FILE" >&2; exit 2; }
if [ "$WAIT_SECS" -gt 0 ]; then
    flock -w "$WAIT_SECS" 9 || {
        echo "nightly_t5: 锁 $LOCK_FILE 被占用（等待 ${WAIT_SECS}s 仍未取到），本次跳过（exit 75）" >&2
        exit 75
    }
else
    flock -n 9 || {
        echo "nightly_t5: 锁 $LOCK_FILE 被占用，本次跳过（exit 75；用 --wait 可等待）" >&2
        exit 75
    }
fi

RUN_ID=$(date +%Y%m%d-%H%M%S)
RUN_NAME="run-$RUN_ID"
if [ -e "$NIGHTLY_DIR/$RUN_NAME" ]; then RUN_NAME="run-$RUN_ID-$$"; fi
RUN_DIR="$NIGHTLY_DIR/$RUN_NAME"
mkdir -p "$RUN_DIR" || { echo "nightly_t5: 无法创建 $RUN_DIR" >&2; exit 2; }
LOG="$RUN_DIR/gate.log"
FINALIZED=0
INTERRUPTED=0
RUN_PID=""

log_line() { printf '%s\n' "$*" >>"$LOG"; }

# ── 信号处理：尽力终止 checkall 进程组；EXIT trap 写兜底 result.json ──
on_signal() {
    INTERRUPTED=1
    printf '\nnightly_t5: 收到中断信号，终止 checkall（pid=%s）...\n' "${RUN_PID:-none}" >&2
    if [ -n "${RUN_PID:-}" ]; then
        kill -TERM -- "-$RUN_PID" 2>/dev/null || kill -TERM "$RUN_PID" 2>/dev/null || true
        wait "$RUN_PID" 2>/dev/null || true
        RUN_PID=""
    fi
    exit 130
}
trap on_signal INT TERM

# ── 结果 JSON（正常结束与异常退出共用）─────────────────────────────
parse_gates() {
    local out=$1
    : > "$out"
    [ -f "$LOG" ] || return 0
    local name status secs detail
    while IFS=$'\t' read -r name status secs detail; do
        [ -n "$name" ] || continue
        printf '{"name":"%s","status":"%s","seconds":%s,"detail":"%s"}\n' \
            "$(json_str "$name")" "$(json_str "$status")" "$(time_to_secs "$secs")" "$(json_str "$detail")"
    done < <(awk '
        /^================ 汇总/ { insum=1; next }
        !insum { next }
        /^结果：/ { insum=0; next }
        /^TOTAL[[:space:]]/ { next }
        /^闸门[[:space:]]/ { next }
        /^------/ { next }
        NF < 3 { next }
        {
            detail=$0
            sub(/^[[:space:]]*[^[:space:]]+[[:space:]]+[^[:space:]]+[[:space:]]+[^[:space:]]+[[:space:]]*/, "", detail)
            print $1 "\t" $2 "\t" $3 "\t" detail
        }
    ' "$LOG") >"$out"
}

write_result_json() {
    local verdict=$1 gate_rc=$2
    [ -d "$RUN_DIR" ] || return 0
    local end_epoch end_iso duration load_end
    end_epoch=$(now_epoch)
    end_iso=$(iso_now)
    duration=$(awk -v a="$START_EPOCH" -v b="$end_epoch" 'BEGIN{printf "%.1f", b-a}')
    load_end=$(loadavg)

    local gates_tmp="$RUN_DIR/.gates.jsonl"
    parse_gates "$gates_tmp"

    local total_raw total_secs_json
    total_raw=$(awk '/^================ 汇总/{f=1} f && /^TOTAL[[:space:]]/{print $2; exit}' "$LOG" 2>/dev/null || true)
    if [ -n "${total_raw:-}" ]; then
        total_secs_json=$(time_to_secs "$total_raw")
    else
        total_secs_json=null
    fi

    local parsed=false
    grep -q '^================ 汇总' "$LOG" 2>/dev/null && parsed=true

    local passed=0 failed=0 skipped=0
    if [ -s "$gates_tmp" ]; then
        passed=$(grep -c '"status":"PASS"' "$gates_tmp" || true)
        failed=$(grep -c '"status":"FAIL"' "$gates_tmp" || true)
        skipped=$(grep -c '"status":"SKIP"' "$gates_tmp" || true)
    fi

    local failed_items_json=""
    local failed_line failed_items
    failed_line=$(grep -E '^失败项：' "$LOG" 2>/dev/null | tail -n 1 || true)
    failed_items=${failed_line#失败项：}
    if [ -n "$failed_items" ]; then
        failed_items_json=$(printf '%s\n' "$failed_items" | awk '{for(i=1;i<=NF;i++) printf "%s\"%s\"", (c++?",":""), $i}')
    fi

    local gates_json
    gates_json=$(awk 'BEGIN{first=1} {if(!first) printf ",\n"; printf "    %s", $0; first=0} END{if(!first) printf "\n"}' "$gates_tmp" 2>/dev/null || true)

    local failure_json=null
    [ -d "$RUN_DIR/failure" ] && failure_json="\"$(json_str "$(relpath "$RUN_DIR/failure")")\""
    local transfer_json=null
    [ -n "$TRANSFER" ] && transfer_json="\"$(json_str "$TRANSFER")\""
    local push_json=false
    [ "$DO_PUSH" -eq 1 ] && push_json=true
    local quick_json=false
    [ "$MODE" = smoke ] && quick_json=true
    local strict_json
    strict_json=$(json_int "$STRICT_GIT")

    cat >"$RUN_DIR/result.json.tmp" <<EOF
{
  "schema": "pyadamas-nightly/1",
  "run_id": "$(json_str "$RUN_ID")",
  "mode": "$(json_str "$MODE")",
  "quick": $quick_json,
  "verdict": "$(json_str "$verdict")",
  "exit_code": $(json_int "$gate_rc"),
  "checkall_command": "$(json_str "$CMD_STR")",
  "started_at": "$(json_str "$START_ISO")",
  "ended_at": "$(json_str "$end_iso")",
  "duration_s": $duration,
  "repo": {
    "root": "$(json_str "$ROOT")",
    "git_rev": "$(json_str "$GIT_REV")",
    "git_short": "$(json_str "$GIT_SHORT")",
    "git_branch": "$(json_str "$GIT_BRANCH")",
    "dirty_files": $(json_int "$GIT_DIRTY"),
    "base": "$(json_str "$BASE")",
    "base_rev": "$(json_str "$BASE_REV")"
  },
  "host": {
    "hostname": "$(json_str "$HOSTNAME")",
    "nproc": $(json_int "$NPROC"),
    "loadavg_start": "$(json_str "$LOAD_START")",
    "loadavg_end": "$(json_str "$load_end")"
  },
  "env": {
    "jobs": $(json_int "$JOBS"),
    "build_jobs": $(json_int "$BUILD_JOBS"),
    "bin": "$(json_str "$BIN")",
    "suite_build_dir": "$(json_str "$SUITE_BUILD_DIR_REAL")",
    "strict_git": $strict_json,
    "keep_days": $(json_int "$KEEP_DAYS")
  },
  "summary": {
    "parsed": $parsed,
    "gates_total_s": $total_secs_json,
    "passed": $(json_int "$passed"),
    "failed": $(json_int "$failed"),
    "skipped": $(json_int "$skipped"),
    "failed_items": [$failed_items_json],
    "gates": [
$gates_json
    ]
  },
  "artifacts": {
    "log": "$(json_str "$(relpath "$LOG")")",
    "result_json": "$(json_str "$(relpath "$RUN_DIR/result.json")")",
    "failure_dir": $failure_json,
    "latest": "$(json_str "$(relpath "$NIGHTLY_DIR/latest/result.json")")"
  },
  "delivery": {
    "transfer_target": $transfer_json,
    "push_requested": $push_json,
    "note": "delivery 结果见 gate.log 中的 # delivery 行；默认不传输、不推送"
  }
}
EOF
    mv -f "$RUN_DIR/result.json.tmp" "$RUN_DIR/result.json"
    rm -f "$gates_tmp"
}

on_exit_trap() {
    local rc=$?
    trap - EXIT
    if [ "${DRY_RUN:-1}" -eq 1 ] || [ "${FINALIZED:-0}" -eq 1 ]; then
        exit "$rc"
    fi
    FINALIZED=1
    if [ -n "${RUN_DIR:-}" ] && [ -d "${RUN_DIR:-}" ]; then
        local verdict=fail
        if [ "$rc" -eq 130 ] || [ "$rc" -eq 143 ] || [ "$INTERRUPTED" -eq 1 ]; then
            verdict=interrupted
        fi
        write_result_json "$verdict" "$rc"
        ln -sfn "$RUN_NAME" "$NIGHTLY_DIR/latest" 2>/dev/null || true
        printf 'nightly_t5: 异常退出 rc=%s，已写兜底结果 %s\n' "$rc" "$(relpath "$RUN_DIR/result.json")" >&2
    fi
    exit "$rc"
}
trap on_exit_trap EXIT

# ── 日志头 ──────────────────────────────────────────────────────
{
    echo "# nightly_t5 run_id=$RUN_ID mode=$MODE"
    echo "# started_at=$START_ISO host=$HOSTNAME nproc=$NPROC loadavg=$LOAD_START"
    echo "# git=$GIT_SHORT branch=$GIT_BRANCH dirty=$GIT_DIRTY base=$BASE ($BASE_REV)"
    echo "# command=$CMD_STR"
    echo "# bin=$BIN jobs=$JOBS build_jobs=$BUILD_JOBS suite_build_dir=$SUITE_BUILD_DIR_REAL"
    echo "# keep_days=$KEEP_DAYS transfer=${TRANSFER:-<off>} push=$DO_PUSH"
    echo "# ======== checkall 输出开始 ========"
} >>"$LOG"

printf 'nightly_t5: run=%s mode=%s\n' "$RUN_ID" "$MODE" >&2
printf 'nightly_t5: 日志 %s（另开终端 tail -f 可看实时进度）\n' "$(relpath "$LOG")" >&2
printf 'nightly_t5: 命令 %s\n' "$CMD_STR" >&2

# ── 首次运行自举：build/lead 未配置/二进制缺失时先补齐 ───────────────
bootstrap_compiler() {
    if [ ! -f "$ROOT/build/lead/CMakeCache.txt" ]; then
        printf 'nightly_t5: build/lead 未配置，先 cmake configure...\n' >&2
        log_line "# [bootstrap] cmake configure build/lead"
        if ! cmake -S "$ROOT" -B "$ROOT/build/lead" -G Ninja -DCMAKE_BUILD_TYPE=Release >>"$LOG" 2>&1; then
            log_line "# [bootstrap] ERROR: cmake configure 失败"
            return 2
        fi
    fi
    if [ ! -x "$BIN" ]; then
        if [ "$BIN" != "$ROOT/build/lead/pyadamas" ]; then
            log_line "# [bootstrap] ERROR: PYADAMAS_BIN=$BIN 不存在，且不是默认 build/lead 路径，无法自动构建"
            return 2
        fi
        printf 'nightly_t5: 编译器缺失，先 cmake --build build/lead -j%s...\n' "$BUILD_JOBS" >&2
        log_line "# [bootstrap] cmake --build build/lead -j$BUILD_JOBS"
        if ! cmake --build "$ROOT/build/lead" -j"$BUILD_JOBS" >>"$LOG" 2>&1; then
            log_line "# [bootstrap] ERROR: cmake --build 失败"
            return 2
        fi
    fi
    log_line "# [bootstrap] 编译器就绪：$BIN"
    return 0
}

if ! bootstrap_compiler; then
    log_line "# checkall 未启动：编译器 bootstrap 失败"
    write_result_json "error" 2
    FINALIZED=1
    printf 'nightly_t5: 编译器 bootstrap 失败（rc=2），详情 %s\n' "$(relpath "$LOG")" >&2
    exit 2
fi

# ── 跑 checkall（setsid 建进程组，便于信号时整组终止）──────────────
export BUILD_JOBS
export CHECKALL_STRICT_GIT="$STRICT_GIT"
export PYADAMAS_TEST_JOBS="$JOBS"
if command -v setsid >/dev/null 2>&1 && setsid -w true >/dev/null 2>&1; then
    setsid -w bash "$ROOT/tools/checkall.sh" "${CHECKALL_ARGS[@]}" >>"$LOG" 2>&1 &
else
    bash "$ROOT/tools/checkall.sh" "${CHECKALL_ARGS[@]}" >>"$LOG" 2>&1 &
fi
RUN_PID=$!
wait "$RUN_PID"
RC=$?
RUN_PID=""

RUN_END_ISO=$(iso_now)
RUN_END_EPOCH=$(now_epoch)
RUN_DURATION=$(awk -v a="$START_EPOCH" -v b="$RUN_END_EPOCH" 'BEGIN{printf "%.1f", b-a}')
{
    echo "# ======== checkall 输出结束 ========"
    echo "# ended_at=$RUN_END_ISO exit_code=$RC duration_s=$RUN_DURATION loadavg_end=$(loadavg)"
} >>"$LOG"

# ── 自举前端 lane（可选；R73）──────────────────────────────────
LANE_RC=0
if [ "$SELFHOST_LANE" -eq 1 ]; then
    LANE_ARGS=(--lane)
    [ "$SELFHOST_LANE_QUICK" -eq 1 ] && LANE_ARGS+=(--quick)
    [ "$SELFHOST_LANE_MATRIX" -eq 1 ] && LANE_ARGS+=(--matrix)
    log_line "# ======== selfhost lane 开始 ========"
    log_line "# cmd=bash tools/nightly_selfhost.sh ${LANE_ARGS[*]}"
    if TMPDIR="${TMPDIR:-$ROOT/build/tmp}" bash "$ROOT/tools/nightly_selfhost.sh" "${LANE_ARGS[@]}" >>"$LOG" 2>&1; then
        log_line "# selfhost lane: PASS"
    else
        LANE_RC=$?
        [ "$LANE_RC" -eq 0 ] && LANE_RC=1
        log_line "# selfhost lane: FAIL rc=$LANE_RC"
        # checkall 已失败时失败项行已被占用；仅当 checkall 通过时补一行
        [ "$RC" -eq 0 ] && log_line "失败项：selfhost"
    fi
    { echo "# ======== selfhost lane 结束 ========"; echo "# lane_rc=$LANE_RC"; } >>"$LOG"
fi

# ── 失败留证：checkall 下次运行会 rm -rf build/checkall/t5，先复制 ──
if [ "$RC" -ne 0 ]; then
    FAIL_DIR="$RUN_DIR/failure"
    mkdir -p "$FAIL_DIR"
    if [ -d "$ROOT/build/checkall/t5" ]; then
        cp -a "$ROOT/build/checkall/t5" "$FAIL_DIR/checkall-t5" 2>/dev/null || true
    fi
    while IFS= read -r f; do
        [ -f "$f" ] || continue
        cp -a "$f" "$FAIL_DIR/" 2>/dev/null || true
    done < <(grep -oE '/tmp/checkall-[A-Za-z0-9._-]+' "$LOG" 2>/dev/null | sort -u || true)
    if [ "$LANE_RC" -ne 0 ] && [ -d "$ROOT/build/nightly/selfhost/latest" ]; then
        cp -a "$ROOT/build/nightly/selfhost/latest" "$FAIL_DIR/selfhost-lane" 2>/dev/null || true
    fi
    if [ -z "$(ls -A "$FAIL_DIR" 2>/dev/null || true)" ]; then
        rmdir "$FAIL_DIR" 2>/dev/null || true
    else
        log_line "# 失败证据已保留：$(relpath "$FAIL_DIR")/"
    fi
fi

# ── 结论 / result.json ──────────────────────────────────────────
VERDICT=fail
if [ "$INTERRUPTED" -eq 1 ]; then
    VERDICT=interrupted
elif [ "$RC" -eq 0 ] && [ "$LANE_RC" -eq 0 ]; then
    VERDICT=pass
elif [ "$RC" -eq 2 ]; then
    VERDICT=error
fi
write_result_json "$VERDICT" "$RC"
ln -sfn "$RUN_NAME" "$NIGHTLY_DIR/latest" 2>/dev/null || true
FINALIZED=1

# ── 可选传输 / 推送（默认关闭；失败只影响退出码，不改变 verdict）────
DELIVERY_RC=0
DELIVERY_DESC="off"
if [ -n "$TRANSFER" ]; then
    DELIVERY_DESC="transfer=$TRANSFER"
    printf 'nightly_t5: 传输产物 → %s ...\n' "$TRANSFER" >&2
    log_line "# delivery: rsync -a $RUN_DIR/ $TRANSFER/"
    if ! command -v rsync >/dev/null 2>&1; then
        log_line "# delivery: ERROR rsync 不存在"
        DELIVERY_RC=1
    elif rsync -a "$RUN_DIR/" "$TRANSFER/" >>"$LOG" 2>&1; then
        log_line "# delivery: rsync ok"
    else
        log_line "# delivery: ERROR rsync 失败"
        DELIVERY_RC=1
    fi
fi
if [ "$DO_PUSH" -eq 1 ]; then
    if [ "$DELIVERY_DESC" = off ]; then
        DELIVERY_DESC="push=on"
    else
        DELIVERY_DESC="${DELIVERY_DESC};push=on"
    fi
    if [ -z "$PUSH_CMD" ]; then
        log_line "# delivery: ERROR --push 需要 NIGHTLY_PUSH_CMD（默认不推送）"
        printf 'nightly_t5: --push 需要设置 NIGHTLY_PUSH_CMD（默认不推送）\n' >&2
        DELIVERY_RC=1
    else
        printf 'nightly_t5: 执行 push hook...\n' >&2
        log_line "# delivery: push hook: $PUSH_CMD"
        export NIGHTLY_RUN_ID="$RUN_ID"
        export NIGHTLY_RUN_DIR="$RUN_DIR"
        export NIGHTLY_LOG="$LOG"
        export NIGHTLY_JSON="$RUN_DIR/result.json"
        export NIGHTLY_VERDICT="$VERDICT"
        export NIGHTLY_GATE_EXIT_CODE="$RC"
        if bash -c "$PUSH_CMD" >>"$LOG" 2>&1; then
            log_line "# delivery: push hook ok"
        else
            log_line "# delivery: ERROR push hook 失败"
            DELIVERY_RC=1
        fi
    fi
fi

OUT_RC=$RC
if [ "$DELIVERY_RC" -ne 0 ] && [ "$OUT_RC" -eq 0 ]; then
    OUT_RC=4
fi

# ── 保留策略：清理 N 天前的 run-*（latest 是符号链接，-type d 不会命中）──
if [ "$KEEP_DAYS" -gt 0 ]; then
    while IFS= read -r d; do
        case "$d" in
            "$NIGHTLY_DIR"/run-*) rm -rf -- "$d" 2>/dev/null || true ;;
        esac
    done < <(find "$NIGHTLY_DIR" -mindepth 1 -maxdepth 1 -type d -name 'run-*' -mtime +"$KEEP_DAYS" 2>/dev/null || true)
fi

# ── 控制台摘要 ──────────────────────────────────────────────────
printf '\nnightly_t5: verdict=%s checkall_rc=%s duration=%ss mode=%s\n' \
    "$VERDICT" "$RC" "$RUN_DURATION" "$MODE" >&2
printf '  日志    : %s\n' "$(relpath "$LOG")" >&2
printf '  结果JSON: %s\n' "$(relpath "$RUN_DIR/result.json")" >&2
[ -d "$RUN_DIR/failure" ] && printf '  失败证据: %s/\n' "$(relpath "$RUN_DIR/failure")" >&2
[ "$DELIVERY_DESC" != off ] && printf '  传输/推送: %s（rc=%s）\n' "$DELIVERY_DESC" "$DELIVERY_RC" >&2
printf '  latest  : %s\n' "$(relpath "$NIGHTLY_DIR/latest")" >&2

exit "$OUT_RC"
