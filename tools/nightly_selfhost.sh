#!/usr/bin/env bash
# tools/nightly_selfhost.sh —— 自举前端夜间闸门（R73）
#
# 作用：把「自举二进制构建 + 切换验收 + 回退矩阵」固化成可每夜跑的独立闸门；
#       供 nightly_t5.sh 以 NIGHTLY_SELFHOST=1 调用（lane 输出 [PASS]/[FAIL] 行），
#       也可单独 cron：bash tools/nightly_selfhost.sh [--quick] [--matrix] [--lane]
#
# 判据：
#   1) seed 构建成功（selfhost_switch.sh --build，复用 L5/manifest 路径）；
#   2) 切换验收 PASS（canonical -O0 572/572 + e2e/io + tests/run 抽样；--quick 只跑 canonical 48 例）；
#   3) 可选 --matrix：回退矩阵/演练/P0 检查（记录趋势；P0 数只降不升，--strict-matrix 才判失败）。
#
# 产物：build/nightly/selfhost/run-<ts>/{lane.log, result.json, verify.json, matrix*.json}
#       以及 build/nightly/selfhost/latest -> run-<ts>
# 退出码：0 成功；1 闸门失败；2 环境/参数错误。
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TS=${NIGHTLY_SELFHOST_RUN:-$(date +%Y%m%d-%H%M%S)}
BASE_DIR="$ROOT/build/nightly/selfhost"
RUN_DIR="$BASE_DIR/run-$TS"
QUICK=0
MATRIX=0
LANE=0
STRICT_MATRIX=0
STAGE0=${PYADAMAS_BIN:-$ROOT/build/lead/pyadamas}
JOBS=${PYADAMAS_TEST_JOBS:-16}

usage() {
    cat <<EOF
用法: bash tools/nightly_selfhost.sh [选项]
  --quick             验收用快速子集（canonical 48 例）
  --matrix            追加回退矩阵/演练/P0 检查（matrix+fallback+bugs，约 40s）
  --strict-matrix     P0 数超过基线则判失败（默认只记录趋势）
  --lane              输出 checkall 风格 [PASS]/[FAIL] 行（nightly_t5 集成用）
  --stage0 PATH        C++ stage0（默认 build/lead/pyadamas）
  --root DIR          自举切换状态根（默认 build/selfhost-switch）
  --work DIR          产物目录（默认 build/nightly/selfhost/run-<ts>）
  --jobs N            并行度（默认 16）
  -h, --help
EOF
}

ROOT_ARG=""
while [ $# -gt 0 ]; do
    case "$1" in
        --quick) QUICK=1; shift ;;
        --matrix) MATRIX=1; shift ;;
        --strict-matrix) STRICT_MATRIX=1; shift ;;
        --lane) LANE=1; shift ;;
        --stage0) STAGE0=$2; shift 2 ;;
        --root) ROOT_ARG=$2; shift 2 ;;
        --work) RUN_DIR=$2; shift 2 ;;
        --jobs) JOBS=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "nightly_selfhost: 未知参数 $1" >&2; usage >&2; exit 2 ;;
    esac
done

command -v flock >/dev/null 2>&1 || { echo "nightly_selfhost: 需要 flock" >&2; exit 2; }
[ -x "$STAGE0" ] || { echo "nightly_selfhost: stage0 不存在: $STAGE0" >&2; exit 2; }
mkdir -p "$RUN_DIR" || exit 2
LOG="$RUN_DIR/lane.log"
SWITCH_ARGS=(--stage0 "$STAGE0")
[ -n "$ROOT_ARG" ] && SWITCH_ARGS+=(--root "$ROOT_ARG")

LOCK="$BASE_DIR/nightly_selfhost.lock"
mkdir -p "$BASE_DIR"
exec 9>"$LOCK" || { echo "nightly_selfhost: 无法打开锁 $LOCK" >&2; exit 2; }
if ! flock -n 9; then echo "nightly_selfhost: 已有实例在跑（$LOCK）" >&2; exit 2; fi

export TMPDIR="${TMPDIR:-$ROOT/build/tmp}"
mkdir -p "$TMPDIR"
export PYADAMAS_TEST_JOBS="$JOBS"

START_EPOCH=$(date +%s)
LANE_RC=0
GATES=""
log() { printf '%s\n' "$*" >>"$LOG"; }
lane_line() { log "$1"; [ "$LANE" -eq 1 ] && printf '%s\n' "$1"; }
elapsed() { echo $(( $(date +%s) - $1 )); }

log "# nightly_selfhost start ts=$TS root=$ROOT stage0=$STAGE0 quick=$QUICK matrix=$MATRIX"
log "# host=$(uname -srm) jobs=$JOBS"

# ── 1) seed 构建 ────────────────────────────────────────────────
T0=$(date +%s)
if bash "$ROOT/tools/selfhost_switch.sh" "${SWITCH_ARGS[@]}" --build >>"$LOG" 2>&1; then
    SEED_SHA=$(python3 - "${ROOT_ARG:-$ROOT/build/selfhost-switch}" <<'PY' 2>/dev/null || true
import json,sys,os
p=os.path.join(sys.argv[1],'artifacts','manifest.json')
try:
    d=json.load(open(p))
    print(d.get('seed',{}).get('sha256','?')[:16], d.get('seed',{}).get('bytes','?'))
except Exception:
    print('? ?')
PY
    )
    D=$(elapsed "$T0")
    lane_line "[PASS] selfhost-seed    ${D}s  seed=${SEED_SHA}"
else
    D=$(elapsed "$T0")
    lane_line "[FAIL] selfhost-seed    ${D}s  seed 构建失败（日志 $LOG）"
    LANE_RC=1
fi

# ── 2) 切换验收 ────────────────────────────────────────────────
if [ "$LANE_RC" -eq 0 ]; then
    T0=$(date +%s)
    VERIFY_ARGS=(--stage0 "$STAGE0" --verify)
    [ -n "$ROOT_ARG" ] && VERIFY_ARGS+=(--root "$ROOT_ARG")
    [ "$QUICK" -eq 1 ] && VERIFY_ARGS+=(--quick)
    if bash "$ROOT/tools/selfhost_switch.sh" "${VERIFY_ARGS[@]}" >>"$LOG" 2>&1; then
        D=$(elapsed "$T0")
        lane_line "[PASS] selfhost-verify  ${D}s  $( [ "$QUICK" -eq 1 ] && echo 'quick' || echo 'full' ) 验收 PASS"
    else
        D=$(elapsed "$T0")
        lane_line "[FAIL] selfhost-verify  ${D}s  验收失败（见 $LOG / verify.json）"
        LANE_RC=1
    fi
fi

# ── 3) 回退矩阵 / 演练 / P0（可选）─────────────────────────────
MATRIX_JSON=""
if [ "$MATRIX" -eq 1 ] && [ "$LANE_RC" -eq 0 ]; then
    T0=$(date +%s)
    MW="$RUN_DIR/matrix-work"
    SEED_BIN="${ROOT_ARG:-$ROOT/build/selfhost-switch}/artifacts/bin/pyadamas-selfhost"
    RT_O="${ROOT_ARG:-$ROOT/build/selfhost-switch}/artifacts/bin/rt.o"
    if python3 "$ROOT/tools/selfhost_fallback_matrix.py" matrix --stage0 "$STAGE0" --seed "$SEED_BIN" --rt-o "$RT_O" --jobs "$JOBS" --work "$MW" >>"$LOG" 2>&1 \
       && python3 "$ROOT/tools/selfhost_fallback_matrix.py" fallback --work "$MW" --samples 24 --link-samples 8 >>"$LOG" 2>&1 \
       && python3 "$ROOT/tools/selfhost_fallback_matrix.py" bugs --work "$MW" >>"$LOG" 2>&1; then
        MATRIX_JSON="$MW/matrix.json"
        SUMMARY=$(python3 - "$MW" <<'PY' 2>/dev/null || true
import json,sys,os
w=sys.argv[1]
try:
    m=json.load(open(os.path.join(w,'matrix.json')))
    f=json.load(open(os.path.join(w,'fallback.json')))
    b=json.load(open(os.path.join(w,'bugs.json')))
    fs=f.get('summary',{})
    print('pa_accept=%s reject=%s link_fail=%s fallback=%s/%s p0=%s' % (
        m.get('summary',{}).get('pa_accept','?'), m.get('summary',{}).get('pa_reject','?'),
        m.get('summary',{}).get('pa_link_fail','?'), fs.get('pass_count','?'), fs.get('samples','?'),
        len(b.get('cases',[]))))
except Exception as e:
    print('summary-error', e)
PY
        )
        D=$(elapsed "$T0")
        P0=$(printf '%s' "$SUMMARY" | sed -n 's/.*p0=\([0-9]*\).*/\1/p')
        BASELINE="$BASE_DIR/p0-baseline.txt"
        if [ -n "$P0" ]; then
            [ -f "$BASELINE" ] || echo "$P0" >"$BASELINE"
            PREV=$(cat "$BASELINE" 2>/dev/null || echo "$P0")
            if [ "$STRICT_MATRIX" -eq 1 ] && [ "$P0" -gt "$PREV" ]; then
                lane_line "[FAIL] selfhost-matrix  ${D}s  P0 上升: $PREV -> $P0（$SUMMARY）"
                LANE_RC=1
            else
                lane_line "[PASS] selfhost-matrix  ${D}s  $SUMMARY（P0 基线 $PREV）"
                [ "$P0" -lt "$PREV" ] && echo "$P0" >"$BASELINE"
            fi
        else
            lane_line "[PASS] selfhost-matrix  ${D}s  $SUMMARY"
        fi
    else
        D=$(elapsed "$T0")
        lane_line "[FAIL] selfhost-matrix  ${D}s  矩阵/演练失败（见 $LOG）"
        LANE_RC=1
    fi
fi

# ── 4) 结果 json + latest ─────────────────────────────────────
END_EPOCH=$(date +%s)
DURATION=$(( END_EPOCH - START_EPOCH ))
VERDICT=pass
[ "$LANE_RC" -ne 0 ] && VERDICT=fail
python3 - "$RUN_DIR" "$VERDICT" "$DURATION" "$QUICK" "$MATRIX" "${SEED_SHA:-?}" <<'PY' >>"$LOG" 2>&1
import json,sys,os,datetime
d,verdict,dur,quick,matrix,sha=sys.argv[1:7]
out={'schema':'pyadamas-nightly-selfhost/1','at':datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
     'verdict':verdict,'duration_s':float(dur),'quick':quick=='1','matrix':matrix=='1','seed':sha,
     'run_dir':d}
json.dump(out,open(os.path.join(d,'result.json'),'w'),ensure_ascii=False,indent=1)
print('wrote',os.path.join(d,'result.json'))
PY
rm -f "$BASE_DIR/latest.tmp"; ln -sfn "run-$TS" "$BASE_DIR/latest.tmp" && mv -Tf "$BASE_DIR/latest.tmp" "$BASE_DIR/latest" 2>/dev/null || true

if [ "$LANE" -eq 0 ]; then
    echo "nightly_selfhost: verdict=$VERDICT duration=${DURATION}s"
    echo "  日志: $LOG"
    echo "  结果: $RUN_DIR/result.json"
fi
[ "$LANE" -eq 1 ] && echo "# nightly_selfhost: verdict=$VERDICT duration=${DURATION}s log=$LOG" >>"$LOG"
exit "$LANE_RC"
