#!/usr/bin/env bash
# nightly_t5.sh - nightly T5 full gate automation (draft)
#
# Scope: a thin wrapper for orchestration, evidence retention, and result files. It does not modify
# tools/checkall.sh and does not install any scheduled task (cron/systemd examples in
# docs/arch/154-r66-nightly-draft.md; enabling requires human approval).
#
# By default it runs the native dual-chain release verification once; logs, result JSON, and failure
# evidence go under build/nightly/. flock ensures only one run per checkout at a time.
#
# Usage:
#   bash tools/nightly_t5.sh --dry-run       # print the plan only (no dirs, no lock, no gate)
#   bash tools/nightly_t5.sh                 # full dual-chain release verification
#   bash tools/nightly_t5.sh --quick         # smoke only, no self-build
#   bash tools/nightly_t5.sh --wait          # wait up to 600s for the lock (default 0 = exit 75 immediately)
#   bash tools/nightly_t5.sh --wait=120 --base origin/master --jobs 16
#   bash tools/nightly_t5.sh --transfer /var/log/pyadamas   # optional: rsync this run's artifacts to DEST
#   bash tools/nightly_t5.sh --push          # optional: run NIGHTLY_PUSH_CMD (no push by default)
#
# Exit codes: 0=pass; 1=gate failure; 2=usage/environment error; 4=gate passed but transfer/push failed;
#             75=lock busy (schedulers may treat this as skip, not failure).
#
# Common environment variables:
#   NIGHTLY_DIR            artifact root (default <repo>/build/nightly)
#   NIGHTLY_JOBS           checkall parallelism (default 16; same as checkall --jobs)
#   NIGHTLY_BASE           checkall diff base (default origin/master)
#   NIGHTLY_LOCK_WAIT      lock wait seconds (default for --wait; 0=non-blocking)
#   NIGHTLY_KEEP_DAYS      run-* retention days (default 14; 0=no cleanup)
#   NIGHTLY_TRANSFER       same as --transfer
#   NIGHTLY_PUSH_CMD       command run by --push (default empty = no push; see docs for examples)
#   PYADAMAS_BUILD_DIR     shared build dir for compiler and tests (default build/native)
#
# Details/criteria/failure handling/scheduler setup: docs/arch/154-r66-nightly-draft.md
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd) || {
    echo "nightly_t5: 无法定位仓库根" >&2
    exit 2
}
cd "$ROOT" || exit 2

# -- default parameters (all overridable via environment) --
MODE=full               # full | smoke
DRY_RUN=0
WAIT_SECS=${NIGHTLY_LOCK_WAIT:-0}
BASE=${NIGHTLY_BASE:-${PYADAMAS_DIFF_BASE:-origin/master}}
JOBS=${NIGHTLY_JOBS:-${PYADAMAS_TEST_JOBS:-16}}
KEEP_DAYS=${NIGHTLY_KEEP_DAYS:-14}
NIGHTLY_DIR=${NIGHTLY_DIR:-$ROOT/build/nightly}
LOCK_FILE=${NIGHTLY_LOCK:-$NIGHTLY_DIR/nightly.lock}
TRANSFER=${NIGHTLY_TRANSFER:-}
DO_PUSH=0
PUSH_CMD=${NIGHTLY_PUSH_CMD:-}
export PYADAMAS_BUILD_DIR=${PYADAMAS_BUILD_DIR:-$ROOT/build/native}
BIN=$PYADAMAS_BUILD_DIR/pyadamas
SUITE_BUILD_DIR_REAL=$PYADAMAS_BUILD_DIR
STRICT_GIT=${CHECKALL_STRICT_GIT:-0}
# /tmp is often tmpfs (36G here) and old temp files can accumulate until it hits ENOSPC;
# nightly pins TMPDIR to the disk-backed build/tmp (override with NIGHTLY_TMPDIR).
NIGHTLY_TMPDIR=${NIGHTLY_TMPDIR:-$ROOT/build/tmp}
mkdir -p "$NIGHTLY_TMPDIR" 2>/dev/null || true
if [ -d "$NIGHTLY_TMPDIR" ]; then export TMPDIR="$NIGHTLY_TMPDIR"; fi

# -- helpers --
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
  --quick            仅运行原生冒烟（无自编）
  --wait[=SEC]       锁被占用时最多等待 SEC 秒（默认 600；不带 --wait 时非阻塞）
  --base REV         checkall 的 diff 基线（默认 origin/master；T5 不按改动面裁剪，仅记录）
  --jobs N           checkall 并行度（默认 16）
  --transfer DEST    可选：本次 run 目录 rsync 到 DEST（远端目录需预先存在）
  --push             可选：执行 NIGHTLY_PUSH_CMD（默认不推送）
  -h|--help          打印本帮助

环境变量: NIGHTLY_DIR / NIGHTLY_JOBS / NIGHTLY_BASE / NIGHTLY_LOCK_WAIT /
          NIGHTLY_KEEP_DAYS / NIGHTLY_TRANSFER / NIGHTLY_PUSH_CMD / PYADAMAS_BUILD_DIR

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

# -- argument parsing --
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
if [ "${NIGHTLY_SELFHOST:-0}" != 0 ]; then
    die_usage "NIGHTLY_SELFHOST 已退役；默认发布验证已包含双链自举"
fi
case "$KEEP_DAYS" in ''|*[!0-9]*) die_usage "NIGHTLY_KEEP_DAYS 必须是非负整数" ;; esac
case "$STRICT_GIT" in 0|1) ;; *) die_usage "CHECKALL_STRICT_GIT 只能是 0 或 1" ;; esac

[ -f "$ROOT/tools/checkall.sh" ] || die_usage "找不到 tools/checkall.sh（仓库根 $ROOT）"

# -- run info snapshot (shared by dry-run and real runs) --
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

if [ "$MODE" = smoke ]; then
    MODE_DESC="原生冒烟（--smoke）"
    CHECKALL_ARGS=(--smoke)
else
    MODE_DESC="原生双链发布验证（--release）"
    CHECKALL_ARGS=(--release)
fi
CHECKALL_ARGS+=(--jobs "$JOBS")
[ -n "$BASE" ] && CHECKALL_ARGS+=(--base "$BASE")
CMD_STR="bash tools/checkall.sh ${CHECKALL_ARGS[*]}"

# -- dry-run: read-only plan with no side effects --
if [ "$DRY_RUN" -eq 1 ]; then
    plan_id=$(date +%Y%m%d-%H%M%S)
    plan_dir="$NIGHTLY_DIR/run-$plan_id"
    plan_dirty_desc="$GIT_DIRTY 个未提交变更"
    if [ "$GIT_DIRTY" -eq 0 ]; then plan_dirty_desc="干净"; fi
    bin_desc="由 checkall 统一配置和构建"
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
  失败证据      : 保存本轮原生验证失败报告和日志
  传输/推送     : $deliver_desc
  保留策略      : 清理 ${KEEP_DAYS} 天前的 run-*（0=不清理；成功/失败都按此保留）
  并行度        : jobs=$JOBS
  临时目录      : ${TMPDIR:-（未设置）}（NIGHTLY_TMPDIR 可覆盖）
  判据          : checkall 退出码 0 → PASS；非 0 → FAIL/ERROR（SKIP 不算失败，见 result.json）
（dry-run 结束：未创建目录、未获取锁、未运行任何闸门）
EOF
    exit 0
fi

# -- directories / lock / run dir --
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

# -- signal handling: try to terminate the checkall process group; EXIT trap writes a fallback result.json --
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

# -- result JSON (shared by normal and abnormal exits) --
# Accept only the report just written by this native gate run; startup failure must not reuse a previous pass.
native_summary() {
    local report="$PYADAMAS_BUILD_DIR/gate-${MODE}.json"
    [ -e "$RUN_DIR/.started" ] && [ "$report" -nt "$RUN_DIR/.started" ] || return 1
    python3 - "$report" "$MODE" <<'PY'
import json, sys
from pathlib import Path
doc = json.loads(Path(sys.argv[1]).read_bytes())
if doc["mode"] != sys.argv[2] or not doc["lanes"]:
    raise SystemExit("unexpected gate report")
gates = [dict(name=name, status="FAIL" if row["rc"] else "PASS", seconds=row["seconds"], detail="")
         for name, row in doc["lanes"].items()]
print(json.dumps(dict(parsed=True, gates_total_s=doc["seconds"], gates=gates,
                      passed=sum(g["status"] == "PASS" for g in gates),
                      failed=len(doc["failures"]), skipped=0, failed_items=doc["failures"])))
PY
}

write_result_json() {
    local verdict=$1 gate_rc=$2
    [ -d "$RUN_DIR" ] || return 0
    local end_epoch end_iso duration load_end
    end_epoch=$(now_epoch)
    end_iso=$(iso_now)
    duration=$(awk -v a="$START_EPOCH" -v b="$end_epoch" 'BEGIN{printf "%.1f", b-a}')
    load_end=$(loadavg)

    local summary
    if ! summary=$(native_summary); then
        summary='{"parsed":false,"gates_total_s":null,"passed":0,"failed":0,"skipped":0,"failed_items":[],"gates":[]}'
    fi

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
    "build_jobs": $(json_int "$JOBS"),
    "bin": "$(json_str "$BIN")",
    "suite_build_dir": "$(json_str "$SUITE_BUILD_DIR_REAL")",
    "strict_git": $strict_json,
    "keep_days": $(json_int "$KEEP_DAYS")
  },
  "summary": $summary,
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

# -- log header --
{
    echo "# nightly_t5 run_id=$RUN_ID mode=$MODE"
    echo "# started_at=$START_ISO host=$HOSTNAME nproc=$NPROC loadavg=$LOAD_START"
    echo "# git=$GIT_SHORT branch=$GIT_BRANCH dirty=$GIT_DIRTY base=$BASE ($BASE_REV)"
    echo "# command=$CMD_STR"
    echo "# bin=$BIN jobs=$JOBS  suite_build_dir=$SUITE_BUILD_DIR_REAL"
    echo "# keep_days=$KEEP_DAYS transfer=${TRANSFER:-<off>} push=$DO_PUSH"
    echo "# ======== checkall 输出开始 ========"
} >>"$LOG"

printf 'nightly_t5: run=%s mode=%s\n' "$RUN_ID" "$MODE" >&2
printf 'nightly_t5: 日志 %s（另开终端 tail -f 可看实时进度）\n' "$(relpath "$LOG")" >&2
printf 'nightly_t5: 命令 %s\n' "$CMD_STR" >&2

# checkall configures and builds once; do not pre-build an unused compiler in another directory.
: > "$RUN_DIR/.started" || exit 2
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

# Collect only failure reports produced during this run.
if [ "$RC" -ne 0 ]; then
    FAIL_DIR="$RUN_DIR/failure"
    mkdir -p "$FAIL_DIR"
    for f in "$PYADAMAS_BUILD_DIR"/failed-*.json "$PYADAMAS_BUILD_DIR/gate-${MODE}.json"; do
        [ -f "$f" ] && [ "$f" -nt "$RUN_DIR/.started" ] || continue
        cp -a "$f" "$FAIL_DIR/" || true
    done
    if [ -z "$(ls -A "$FAIL_DIR" 2>/dev/null || true)" ]; then
        rmdir "$FAIL_DIR" 2>/dev/null || true
    else
        log_line "# 失败证据已保留：$(relpath "$FAIL_DIR")/"
    fi
fi

# -- verdict / result.json --
VERDICT=fail
if [ "$INTERRUPTED" -eq 1 ]; then
    VERDICT=interrupted
elif [ "$RC" -eq 0 ]; then
    VERDICT=pass
elif [ "$RC" -eq 2 ]; then
    VERDICT=error
fi
write_result_json "$VERDICT" "$RC"
ln -sfn "$RUN_NAME" "$NIGHTLY_DIR/latest" 2>/dev/null || true
FINALIZED=1

# -- optional transfer / push (off by default; failures only affect the exit code, not the verdict) --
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

# -- retention: remove run-* older than N days (latest is a symlink, -type d will not match it) --
if [ "$KEEP_DAYS" -gt 0 ]; then
    while IFS= read -r d; do
        case "$d" in
            "$NIGHTLY_DIR"/run-*) rm -rf -- "$d" 2>/dev/null || true ;;
        esac
    done < <(find "$NIGHTLY_DIR" -mindepth 1 -maxdepth 1 -type d -name 'run-*' -mtime +"$KEEP_DAYS" 2>/dev/null || true)
fi

# -- console summary --
printf '\nnightly_t5: verdict=%s checkall_rc=%s duration=%ss mode=%s\n' \
    "$VERDICT" "$RC" "$RUN_DURATION" "$MODE" >&2
printf '  日志    : %s\n' "$(relpath "$LOG")" >&2
printf '  结果JSON: %s\n' "$(relpath "$RUN_DIR/result.json")" >&2
[ -d "$RUN_DIR/failure" ] && printf '  失败证据: %s/\n' "$(relpath "$RUN_DIR/failure")" >&2
[ "$DELIVERY_DESC" != off ] && printf '  传输/推送: %s（rc=%s）\n' "$DELIVERY_DESC" "$DELIVERY_RC" >&2
printf '  latest  : %s\n' "$(relpath "$NIGHTLY_DIR/latest")" >&2

exit "$OUT_RC"
