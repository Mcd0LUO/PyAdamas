#!/usr/bin/env bash
# tools/ci_selfhost.sh —— 自举前端 CI 闸门（R73）：seed 构建 → 切换验收 → 回退矩阵阈值 → artifact manifest
#
# 定位：本地与 CI 通用的一条命令，把 R72/R73 落地的「自举切换通道」接进持续集成/发布前检查：
#   [1/5] seed 构建   复用 tools/selfhost_switch.sh --build（C++ stage0 从 L5 拼合源构建自举二进制并装配
#                     artifacts 布局）；本脚本不改 src/runtime/selfhost，也不改编译器行为；
#   [2/5] 切换验收    tools/selfhost_switch.sh --verify [--quick]：canonical -O0 逐字节 + e2e/io + tests/run 抽样；
#   [3/5] 回退矩阵    tools/selfhost_fallback_matrix.py matrix/fallback/bugs：覆盖矩阵 + 「pa 失败→stage0」
#                     回退产物 stdout+rc 逐字节 + P0 候选复核（数据不是失败，阈值才判）；
#   [4/5] 阈值检查    tools/selfhost_ci_baseline.json（基线）→ 回退 parity / 接受率 / P0 / stage0 拒绝数；
#   [5/5] 产物        <out>/manifest.json（artifact manifest：sha/数字/阈值/命令）+ 矩阵 json +
#                     pyadamas-selfhost-<head>.tar.gz（artifacts 打包，供 CI upload-artifact）。
#
# 口径/背景：docs/arch/169-r73-ci-rollback.md；通道设计：docs/arch/164-r72-selfhost-switch.md。
# 本脚本只读 src/runtime/selfhost，所有产物写 --out（默认 build/ci-selfhost/run-<ts>，已被 .gitignore 的 build/ 覆盖）。
#
# 用法（仓库根执行）：
#   bash tools/ci_selfhost.sh                    # 默认：quick 验收 + 矩阵阈值 + 打包（CI 用）
#   bash tools/ci_selfhost.sh --full             # 全量验收（canonical 572 例）+ 矩阵
#   bash tools/ci_selfhost.sh --no-matrix        # 只 seed + quick verify（本地快跑）
#   bash tools/ci_selfhost.sh --dry-run          # 只打印计划（零写盘、零构建、零外部命令副作用）
#   bash tools/ci_selfhost.sh --update-baseline  # 用本次实测刷新阈值基线（本地手动，随 PR 提交）
#
# 选项：
#   --quick / --full         验收口径（默认 quick；--full = canonical 全量）
#   --matrix / --no-matrix   回退矩阵/阈值（默认开）
#   --samples N              fallback 回退演练样本数（默认 24）
#   --link-samples N         fallback 链接失败样本数（默认 8）
#   --jobs N                 并行度（默认 PYADAMAS_TEST_JOBS 或 nproc）
#   --out DIR                产物目录（默认 build/ci-selfhost/run-<ts>）
#   --root DIR               selfhost 切换状态目录（默认 build/ci-selfhost/state）
#   --stage0 PATH            C++ stage0（默认 PYADAMAS_STAGE0 → build/lead/pyadamas → 主树 build/lead/pyadamas）
#   --baseline FILE          阈值基线（默认 tools/selfhost_ci_baseline.json）
#   --min-accept-rate PCT    接受率下限（覆盖基线；默认取基线 / 内置 54.4）
#   --max-p0 N               P0 候选上限（覆盖基线；默认取基线 / 内置 17）
#   --update-baseline        先按本次实测刷新阈值基线再判（需要矩阵数据；本地手动，随 PR 提交）
#   --no-package             不打包 artifacts tar.gz（只写 manifest）
#   --summary FILE           只把 manifest.json 渲染成 markdown 摘要（CI job summary 用；零副作用）
#   --dry-run                只打印计划，不写盘
#   -h, --help               帮助
#
# 退出码：0 全部门过；1 闸门失败（构建/验收/阈值）；2 环境/参数错误（含 stage0/依赖缺失）。
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TS=${CI_SELFHOST_RUN:-$(date +%Y%m%d-%H%M%S)}
OUT="$ROOT/build/ci-selfhost/run-$TS"
STATE_ROOT="$ROOT/build/ci-selfhost/state"
STAGE0=${PYADAMAS_STAGE0:-}
BASELINE="$ROOT/tools/selfhost_ci_baseline.json"
QUICK=1
MATRIX=1
SAMPLES=24
LINK_SAMPLES=8
JOBS=${PYADAMAS_TEST_JOBS:-16}
DRY_RUN=0
UPDATE_BASELINE=0
PACKAGE=1
MIN_ACCEPT_RATE=""
MAX_P0=""
SUMMARY_FILE=""

say() { echo "$*"; }
err() { echo "ci_selfhost: $*" >&2; }
die() { err "$*"; exit 2; }
nowms() { date +%s%3N; }
secs() { echo $(( ($(nowms) - $1) / 1000 )); }

usage() {
  local end
  end=$(( $(grep -n '^set -uo pipefail' "$0" | head -1 | cut -d: -f1) - 1 ))
  sed -n "2,${end}p" "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --quick) QUICK=1; shift ;;
    --full) QUICK=0; shift ;;
    --matrix) MATRIX=1; shift ;;
    --no-matrix) MATRIX=0; shift ;;
    --samples) [ $# -ge 2 ] || die "--samples 缺值"; SAMPLES=$2; shift 2 ;;
    --link-samples) [ $# -ge 2 ] || die "--link-samples 缺值"; LINK_SAMPLES=$2; shift 2 ;;
    --jobs) [ $# -ge 2 ] || die "--jobs 缺值"; JOBS=$2; shift 2 ;;
    --out) [ $# -ge 2 ] || die "--out 缺值"; OUT=$2; shift 2 ;;
    --root) [ $# -ge 2 ] || die "--root 缺值"; STATE_ROOT=$2; shift 2 ;;
    --stage0) [ $# -ge 2 ] || die "--stage0 缺值"; STAGE0=$2; shift 2 ;;
    --baseline) [ $# -ge 2 ] || die "--baseline 缺值"; BASELINE=$2; shift 2 ;;
    --min-accept-rate) [ $# -ge 2 ] || die "--min-accept-rate 缺值"; MIN_ACCEPT_RATE=$2; shift 2 ;;
    --max-p0) [ $# -ge 2 ] || die "--max-p0 缺值"; MAX_P0=$2; shift 2 ;;
    --update-baseline) UPDATE_BASELINE=1; shift ;;
    --no-package) PACKAGE=0; shift ;;
    --summary) [ $# -ge 2 ] || die "--summary 缺值"; SUMMARY_FILE=$2; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "未知参数 $1（--help 看用法）" ;;
  esac
done

# 相对路径统一挂到仓库根（脚本从任意 cwd 可用）。
case "$OUT" in /*) ;; *) OUT=$ROOT/$OUT ;; esac
case "$STATE_ROOT" in /*) ;; *) STATE_ROOT=$ROOT/$STATE_ROOT ;; esac
case "$BASELINE" in /*) ;; *) BASELINE=$ROOT/$BASELINE ;; esac
case "$STAGE0" in "") ;; /*) ;; *) STAGE0=$ROOT/$STAGE0 ;; esac

# ── --summary：只读渲染 manifest → markdown（CI job summary；零写盘）────────
if [ -n "$SUMMARY_FILE" ]; then
  case "$SUMMARY_FILE" in /*) ;; *) SUMMARY_FILE=$ROOT/$SUMMARY_FILE ;; esac
  python3 - "$SUMMARY_FILE" <<'PY'
import json, sys

path = sys.argv[1]
try:
    m = json.load(open(path, encoding='utf-8'))
except Exception as exc:
    print('manifest 不可读：%s（%s）' % (path, exc)); sys.exit(0)
schema = m.get('schema') or ''
if schema == 'pyadamas-ci-selfhost/1':
    v = m.get('verify') or {}; c = v.get('canonical_o0') or {}; e = v.get('e2e_io') or {}
    mx = m.get('matrix') or {}; fb = m.get('fallback') or {}
    seed = ((m.get('artifacts') or {}).get('seed')) or {}
    print('## selfhost-ci（advisory）')
    print('')
    print('- verdict: **%s**，失败项: %s' % (m.get('verdict'), m.get('failed_steps') or '无'))
    print('- head: `%s`；seed: `%s`（%sB）' % ((m.get('git') or {}).get('head'),
          (seed.get('sha256') or '?')[:16], seed.get('bytes', '?')))
    print('- verify: canonical -O0 %s/%s；e2e/io %s/%s' % (c.get('pass'), c.get('total'), e.get('pass'), e.get('total')))
    print('- matrix: canonical 接受 %s/%s（%s%%）runnable=%s link_fail=%s；P0=%s' % (
          mx.get('pa_canonical_accept'), mx.get('stage0_accept'), mx.get('pa_canonical_accept_rate'),
          mx.get('pa_accept'), mx.get('pa_link_fail'), mx.get('p0_candidates')))
    print('- fallback parity: %s/%s；总耗时 %ss' % (fb.get('pass_count'), fb.get('samples'),
          (m.get('duration_s') or {}).get('total')))
    print('')
    print('artifact manifest: `%s`' % path)
    print('口径：docs/arch/169-r73-ci-rollback.md；命令：tools/ci_selfhost.sh')
elif schema == 'pyadamas-selfhost-switch/1':
    seed = m.get('seed') or {}; l5 = m.get('l5') or {}; st0 = m.get('stage0') or {}
    print('## 自举 seed（advisory，非阻塞）')
    print('')
    print('- seed: `%s`（%sB，%s）' % ((seed.get('sha256') or '?')[:16], seed.get('bytes', '?'),
          seed.get('o_level', '?')))
    print('- L5: `%s`（%s 行，%sB）' % ((l5.get('sha256') or '?')[:16], l5.get('lines', '?'), l5.get('bytes', '?')))
    print('- stage0: `%s`（%s）' % ((st0.get('sha256') or '?')[:16], st0.get('version', '?')))
    print('- 构建时间: %s；git head: %s' % (m.get('built_at', '?'), (m.get('git') or {}).get('head', '?')))
    print('')
    print('本 release 包仍是单 C++ 前端；seed 作为独立 artifact 上传，口径见 docs/arch/169-r73-ci-rollback.md')
else:
    print('未知 manifest schema：%s（%s）' % (schema or '<empty>', path))
PY
  exit 0
fi

SWITCH="$ROOT/tools/selfhost_switch.sh"
MATRIX_PY="$ROOT/tools/selfhost_fallback_matrix.py"
LOG="$OUT/ci.log"
HEAD_SHORT=$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)
TARBALL="$OUT/pyadamas-selfhost-$HEAD_SHORT.tar.gz"

# ── stage0 定位（与 selfhost_seed.sh / selfhost_switch.sh 同口径）────────────
resolve_stage0() {
  [ -n "$STAGE0" ] && return 0
  if [ -x "$ROOT/build/lead/pyadamas" ]; then
    STAGE0=$ROOT/build/lead/pyadamas
  else
    local common
    common=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
    if [ -n "$common" ] && [ -x "$(cd "$common/.." && pwd)/build/lead/pyadamas" ]; then
      STAGE0="$(cd "$common/.." && pwd)/build/lead/pyadamas"
    fi
  fi
}
resolve_stage0

# ── 环境净化（继承的 PYADAMAS_* 会改 codegen/缓存键 → 与 selfhost_seed.sh 同口径）──
CLEAN_ENV=()
while IFS= read -r kv; do
  case "$kv" in
    PYADAMAS_*=*) v=${kv%%=*}; CLEAN_ENV+=("-u" "$v"); unset "$v" ;;
  esac
done < <(env)
run_clean() { env "${CLEAN_ENV[@]}" "$@"; }

# ── 汇总小工具（只读 json；缺失时打印 ?）──────────────────────────
v_summary() {
  local f="$VERIFY_JSON"
  [ -f "$f" ] || return 0
  python3 - "$f" <<'PY' 2>/dev/null || true
import json,sys
d=json.load(open(sys.argv[1],encoding='utf-8'));r=d.get('results',{})
c=r.get('canonical_o0') or {};e=r.get('e2e_io') or {}
print('canonical_o0=%s/%s e2e_io=%s/%s' % (c.get('pass'),c.get('total'),e.get('pass'),e.get('total')))
PY
}
matrix_summary() {
  [ -f "$MATRIX_WORK/matrix.json" ] || return 0
  python3 - "$MATRIX_WORK" <<'PY' 2>/dev/null || true
import json,os,sys
w=sys.argv[1]
def load(n):
    try: return json.load(open(os.path.join(w,n),encoding='utf-8'))
    except Exception: return {}
m=load('matrix.json').get('summary',{});f=load('fallback.json').get('summary',{});b=load('bugs.json').get('summary',{})
acc=(m.get('pa_accept') or 0)+(m.get('pa_link_fail') or 0);tot=m.get('stage0_accept') or 0
rate=('%.2f' % (100.0*acc/tot)) if tot else '?'
print('accept=%s/%s(%s%%) runnable=%s link_fail=%s reject=%s fallback=%s/%s p0=%s' % (
    acc,tot,rate,m.get('pa_accept','?'),m.get('pa_link_fail','?'),m.get('pa_reject','?'),
    f.get('pass_count','?'),f.get('samples','?'),b.get('candidates','?')))
PY
}


# ── 计划（--dry-run 与执行共用同一份命令描述，避免文档/行为漂移）────────
plan_lines() {
  local seed=$STATE_ROOT/artifacts/bin/pyadamas-selfhost
  local rt=$STATE_ROOT/artifacts/bin/rt.o
  say "ci_selfhost 计划（repo=$ROOT）"
  say "  stage0      : ${STAGE0:-<缺失>}"
  say "  rt.o        : ${STAGE0:+$(dirname "$STAGE0")/rt.o}"
  say "  out         : $OUT"
  say "  state root  : $STATE_ROOT"
  say "  verify      : $([ "$QUICK" -eq 1 ] && echo 'quick（canonical 48 例）' || echo 'full（canonical 572 例）')"
  say "  matrix      : $([ "$MATRIX" -eq 1 ] && echo "开（samples=$SAMPLES link-samples=$LINK_SAMPLES jobs=$JOBS）" || echo '关（--no-matrix）')"
  say "  baseline    : $BASELINE$([ -f "$BASELINE" ] && echo '' || echo '（缺失 → 内置默认阈值）')"
  say "  阈值覆盖    : min_accept_rate=${MIN_ACCEPT_RATE:-<基线/内置>} max_p0=${MAX_P0:-<基线/内置>}"
  say "  package     : $([ "$PACKAGE" -eq 1 ] && echo "$TARBALL" || echo '关（--no-package）')"
  say "  TMPDIR      : ${TMPDIR:-$ROOT/build/tmp}"
  say ""
  say "[1/5] env ${CLEAN_ENV[*]:-} bash tools/selfhost_switch.sh --build --stage0 <stage0> --root $STATE_ROOT"
  say "[2/5] ... --verify $([ "$QUICK" -eq 1 ] && echo --quick)"
  if [ "$MATRIX" -eq 1 ]; then
    say "[3/5] python3 tools/selfhost_fallback_matrix.py matrix --stage0 <stage0> --seed $seed --rt-o $rt --work $OUT/matrix --jobs $JOBS"
    say "      python3 tools/selfhost_fallback_matrix.py fallback --work $OUT/matrix --samples $SAMPLES --link-samples $LINK_SAMPLES"
    say "      python3 tools/selfhost_fallback_matrix.py bugs --work $OUT/matrix"
  else
    say "[3/5] 回退矩阵：SKIP（--no-matrix）"
  fi
  say "[4/5] 阈值检查：fallback parity==100%；accept_rate >= 基线；p0 <= 基线；stage0_reject == 0"
  say "[5/5] 写 $OUT/manifest.json$([ "$PACKAGE" -eq 1 ] && echo " + $(basename "$TARBALL")（artifacts 打包）")"
  say ""
  say "退出码：0 全过 / 1 闸门失败 / 2 环境参数错误；--dry-run 不写盘、不构建"
}

if [ "$DRY_RUN" -eq 1 ]; then
  plan_lines
  exit 0
fi

# ── 前置检查（环境/参数错误 → 2）────────────────────────────────────
for t in python3 as cc sha256sum tar; do
  command -v "$t" >/dev/null 2>&1 || die "缺少工具: $t"
done
[ -n "$STAGE0" ] || die "找不到 C++ stage0（--stage0 / PYADAMAS_STAGE0 / build/lead/pyadamas；先 cmake --build build/lead）"
[ -x "$STAGE0" ] || die "stage0 不可执行: $STAGE0"
[ -f "$(dirname "$STAGE0")/rt.o" ] || die "stage0 同目录缺 rt.o: $(dirname "$STAGE0")/rt.o（先构建运行期对象）"
[ -f "$SWITCH" ] || die "缺少 tools/selfhost_switch.sh"
[ -f "$MATRIX_PY" ] || die "缺少 tools/selfhost_fallback_matrix.py"
if [ "$MATRIX" -eq 1 ] && [ ! -f "$ROOT/tests/run_tests.sh" ]; then die "缺少 tests/run_tests.sh（矩阵语料所在仓库不完整）"; fi
mkdir -p "$OUT" "$(dirname "$STATE_ROOT")" "${TMPDIR:-$ROOT/build/tmp}" || die "无法创建产物目录: $OUT"

# 同一 state root 只允许一个实例（避免两路 CI 抢 artifacts/current）。
exec 9>"$STATE_ROOT.lock" || die "无法打开锁 $STATE_ROOT.lock"
if command -v flock >/dev/null 2>&1 && ! flock -n 9; then
  die "已有实例占用 state root（$STATE_ROOT.lock）"
fi

export TMPDIR="${TMPDIR:-$ROOT/build/tmp}"
export PYADAMAS_TEST_JOBS="$JOBS"
: > "$LOG" || die "无法写日志: $LOG"
START=$(nowms)
log() { printf '%s\n' "$*" >>"$LOG"; }
emit() { printf '%s\n' "$*" | tee -a "$LOG"; }

log "# ci_selfhost start ts=$TS head=$HEAD_SHORT repo=$ROOT"
log "# host=$(uname -srm) jobs=$JOBS quick=$QUICK matrix=$MATRIX samples=$SAMPLES"
log "# stage0=$STAGE0"
log "# verify=$( [ "$QUICK" -eq 1 ] && echo quick || echo full )"

VERDICT=fail
FAILED=()
D_BUILD=-1; D_VERIFY=-1; D_MATRIX=-1
VERIFY_JSON=$STATE_ROOT/verify.json
ARTIFACTS=$STATE_ROOT/artifacts
MATRIX_WORK=$OUT/matrix

# ══════════════════════════════════════════════════════════════════════
# [1/5] seed 构建（复用 selfhost_switch --build；C++ stage0 从 L5 拼合源构建）
# ══════════════════════════════════════════════════════════════════════
emit "[1/5] seed 构建：bash tools/selfhost_switch.sh --build（stage0=$STAGE0）"
T=$(nowms)
if run_clean bash "$SWITCH" --build --stage0 "$STAGE0" --root "$STATE_ROOT" >>"$LOG" 2>&1; then
  D_BUILD=$(secs "$T")
  emit "[PASS] selfhost-seed     ${D_BUILD}s"
else
  D_BUILD=$(secs "$T")
  emit "[FAIL] selfhost-seed     ${D_BUILD}s（seed 构建失败；日志 $LOG）"
  FAILED+=(seed)
fi

# ══════════════════════════════════════════════════════════════════════
# [2/5] 切换验收（canonical 逐字节 + e2e/io + tests/run 抽样）
# ══════════════════════════════════════════════════════════════════════
if [ ${#FAILED[@]} -eq 0 ]; then
  VERIFY_ARGS=(--stage0 "$STAGE0" --verify --root "$STATE_ROOT" --jobs "$JOBS")
  [ "$QUICK" -eq 1 ] && VERIFY_ARGS+=(--quick)
  emit "[2/5] 切换验收：--verify$([ "$QUICK" -eq 1 ] && echo ' --quick')（canonical $([ "$QUICK" -eq 1 ] && echo 48 || echo 572) 例）"
  T=$(nowms)
  if run_clean bash "$SWITCH" "${VERIFY_ARGS[@]}" >>"$LOG" 2>&1; then
    D_VERIFY=$(secs "$T")
    emit "[PASS] selfhost-verify   ${D_VERIFY}s  $(v_summary 2>/dev/null || true)"
  else
    D_VERIFY=$(secs "$T")
    emit "[FAIL] selfhost-verify   ${D_VERIFY}s（验收失败；见 $LOG / $VERIFY_JSON）"
    FAILED+=(verify)
  fi
else
  emit "[SKIP] selfhost-verify（seed 未成功）"
fi

# ══════════════════════════════════════════════════════════════════════
# [3/5] 回退矩阵 / fallback parity / P0（数据不是失败；阈值在 [4/5] 判）
# ══════════════════════════════════════════════════════════════════════
if [ "$MATRIX" -eq 1 ] && [ ${#FAILED[@]} -eq 0 ]; then
  SEED_BIN=$ARTIFACTS/bin/pyadamas-selfhost
  RT_O=$ARTIFACTS/bin/rt.o
  emit "[3/5] 回退矩阵：matrix/fallback/bugs（samples=$SAMPLES link-samples=$LINK_SAMPLES jobs=$JOBS）"
  T=$(nowms)
  MATRIX_OK=1
  run_clean python3 "$MATRIX_PY" matrix --stage0 "$STAGE0" --seed "$SEED_BIN" --rt-o "$RT_O" --jobs "$JOBS" --work "$MATRIX_WORK" >>"$LOG" 2>&1 || MATRIX_OK=0
  if [ "$MATRIX_OK" -eq 1 ]; then
    run_clean python3 "$MATRIX_PY" fallback --work "$MATRIX_WORK" --samples "$SAMPLES" --link-samples "$LINK_SAMPLES" --jobs "$JOBS" >>"$LOG" 2>&1 || MATRIX_OK=0
  fi
  if [ "$MATRIX_OK" -eq 1 ]; then
    run_clean python3 "$MATRIX_PY" bugs --work "$MATRIX_WORK" >>"$LOG" 2>&1 || MATRIX_OK=0
  fi
  D_MATRIX=$(secs "$T")
  if [ "$MATRIX_OK" -eq 1 ]; then
    emit "[PASS] selfhost-matrix   ${D_MATRIX}s  $(matrix_summary)"
  else
    emit "[FAIL] selfhost-matrix   ${D_MATRIX}s（矩阵/回退演练命令失败：见 $LOG）"
    FAILED+=(matrix)
  fi
elif [ "$MATRIX" -eq 0 ]; then
  emit "[SKIP] selfhost-matrix（--no-matrix）"
else
  emit "[SKIP] selfhost-matrix（前置步骤失败）"
fi

# ══════════════════════════════════════════════════════════════════════
# [4/5] 阈值检查（基线 → 判 PASS/FAIL）
# ══════════════════════════════════════════════════════════════════════
THRESH_JSON=$OUT/thresholds.json
THRESH_OK=0
if [ "$MATRIX" -eq 1 ] && [ ${#FAILED[@]} -eq 0 ]; then
  T=$(nowms)
  if CI_OUT="$OUT" CI_MATRIX_WORK="$MATRIX_WORK" CI_BASELINE="$BASELINE" \
     CI_MIN_ACCEPT_RATE="$MIN_ACCEPT_RATE" CI_MAX_P0="$MAX_P0" \
     CI_UPDATE_BASELINE="$UPDATE_BASELINE" CI_HEAD="$HEAD_SHORT" CI_STATE_ROOT="$STATE_ROOT" \
     CI_MATRIX="$MATRIX" python3 - <<'PY' 2>&1 | tee -a "$LOG"
import datetime, json, os, sys

out = os.environ['CI_OUT']
work = os.environ['CI_MATRIX_WORK']
baseline_path = os.environ['CI_BASELINE']
matrix_on = os.environ['CI_MATRIX'] == '1'
verify_path = os.path.join(os.environ.get('CI_STATE_ROOT', ''), 'verify.json')

def load(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default

m = load(os.path.join(work, 'matrix.json')) if matrix_on else None
fb = load(os.path.join(work, 'fallback.json')) if matrix_on else None
bugs = load(os.path.join(work, 'bugs.json')) if matrix_on else None
vj = load(verify_path) or load(os.path.join(out, 'verify.json'))

# --update-baseline：先用本次实测刷新基线（本地手动；CI 不跑），再按新阈值判
if os.environ['CI_UPDATE_BASELINE'] == '1' and m and fb:
    ms, fs, bs = m['summary'], fb['summary'], (bugs or {}).get('summary', {})
    canon = (vj or {}).get('results', {}).get('canonical_o0') or {}
    accept = int(ms['pa_accept']) + int(ms['pa_link_fail'])
    rate = round(100.0 * accept / ms['stage0_accept'], 2) if ms['stage0_accept'] else 0.0
    base = dict(schema='pyadamas-ci-selfhost-baseline/1',
                measured_head=os.environ.get('CI_HEAD', '?'),
                measured_at=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                corpus='tests/run', total=ms['total'],
                verify=dict(canonical_o0_pass=canon.get('pass'), canonical_o0_total=canon.get('total')),
                matrix=dict(total=ms['total'], stage0_accept=ms['stage0_accept'],
                            stage0_reject=ms['stage0_reject'],
                            pa_accept=ms['pa_accept'], pa_link_fail=ms['pa_link_fail'],
                            pa_canonical_accept=accept, pa_canonical_accept_rate=rate,
                            pa_accept_rate=ms['pa_accept_rate'], pa_reject=ms['pa_reject'],
                            parity_same=ms['parity_same'], parity_diff=ms['parity_diff'],
                            p0_candidates=ms['p0_candidates']),
                fallback=dict(samples=fs['samples'], fail_count=fs['fail_count']),
                bugs=dict(candidates=bs.get('candidates')),
                thresholds=dict(min_accept_rate=max(0.0, round(rate - 1.0, 2)),
                                max_p0=int(ms['p0_candidates']),
                                max_stage0_reject=int(ms['stage0_reject'])))
    with open(baseline_path, 'w', encoding='utf-8') as f:
        json.dump(base, f, ensure_ascii=False, indent=1); f.write(chr(10))
    print('  baseline 已刷新: %s（min_accept_rate=%.2f%% max_p0=%d）' % (
        baseline_path, base['thresholds']['min_accept_rate'], base['thresholds']['max_p0']))

baseline = load(baseline_path) or {}
bt = baseline.get('thresholds', {})
min_rate = float(os.environ['CI_MIN_ACCEPT_RATE'] or bt.get('min_accept_rate', 54.4))
max_p0 = int(os.environ['CI_MAX_P0'] or bt.get('max_p0', 17))
max_s0_reject = int(bt.get('max_stage0_reject', 0))

checks = []

def check(name, ok, actual, limit, note=''):
    checks.append(dict(name=name, pass_=bool(ok), actual=actual, limit=limit, note=note))
    print('  %-20s %-9s actual=%-10s limit=%-12s %s' % (
        name, 'PASS' if ok else 'FAIL', actual, limit, note))

if m:
    s = m['summary']
    accept = int(s['pa_accept']) + int(s['pa_link_fail'])
    rate = round(100.0 * accept / s['stage0_accept'], 2) if s['stage0_accept'] else 0.0
    check('accept_rate', rate >= min_rate, '%.2f%%' % rate, '>= %.2f%%' % min_rate,
          'canonical 接受=%d/%d（runnable=%d，link_fail=%d）' % (
              accept, s['stage0_accept'], s['pa_accept'], s['pa_link_fail']))
    check('p0_candidates', int(s['p0_candidates']) <= max_p0,
          s['p0_candidates'], '<= %d' % max_p0, 'P0 候选只降不升')
    check('stage0_reject', int(s['stage0_reject']) <= max_s0_reject,
          s['stage0_reject'], '<= %d' % max_s0_reject, '矩阵语料 stage0 拒绝数')
if fb:
    fs = fb['summary']
    check('fallback_parity', fs['fail_count'] == 0 and fs['all_stdout_same'] and fs['all_rc_same'],
          '%d/%d' % (fs['pass_count'], fs['samples']), '100%', '回退产物 stdout+rc == 纯 stage0')
if bugs:
    bs = bugs['summary']
    check('bugs_review', bs['candidates'] == len(bugs.get('cases', [])),
          bs['candidates'], '== cases', 'P0 候选逐例复核完成')

report = dict(schema='pyadamas-ci-selfhost-thresholds/1',
              baseline=os.path.abspath(baseline_path) if os.path.isfile(baseline_path) else None,
              baseline_present=os.path.isfile(baseline_path),
              thresholds=dict(min_accept_rate=min_rate, max_p0=max_p0,
                              max_stage0_reject=max_s0_reject),
              measurements=dict(
                  canonical_accept=(int(m['summary']['pa_accept']) + int(m['summary']['pa_link_fail'])) if m else None,
                  runnable=int(m['summary']['pa_accept']) if m else None,
                  fallback_parity=('%d/%d' % (fb['summary']['pass_count'], fb['summary']['samples'])) if fb else None,
                  p0=int(m['summary']['p0_candidates']) if m else None),
              checks=[dict(name=c['name'], pass_=c['pass_'], actual=c['actual'], limit=c['limit'], note=c['note']) for c in checks],
              ok=all(c['pass_'] for c in checks) and bool(checks))
with open(os.path.join(out, 'thresholds.json'), 'w', encoding='utf-8') as f:
    json.dump(report, f, ensure_ascii=False, indent=1); f.write(chr(10))

print('阈值检查：%s（baseline=%s）' % ('PASS' if report['ok'] else 'FAIL',
                                   os.path.basename(baseline_path) if report['baseline_present'] else '<内置默认>'))
sys.exit(0 if report['ok'] else 1)
PY
  then
    THRESH_OK=1
    emit "[PASS] selfhost-thresh   $(matrix_summary)"
  else
    THRESH_OK=0
    emit "[FAIL] selfhost-thresh（阈值超限；见 $THRESH_JSON）"
    FAILED+=(thresholds)
  fi
elif [ "$MATRIX" -eq 0 ]; then
  emit "[SKIP] selfhost-thresh（--no-matrix：不做阈值判定，本地快跑口径）"
else
  emit "[SKIP] selfhost-thresh（前置步骤失败）"
fi

# ══════════════════════════════════════════════════════════════════════
# [5/5] 产物：把矩阵/验收 json 收进 out，打包 artifacts，写 manifest.json
# ══════════════════════════════════════════════════════════════════════
for f in verify.json; do [ -f "$STATE_ROOT/$f" ] && cp -f "$STATE_ROOT/$f" "$OUT/$f"; done
cp -f "$ARTIFACTS/manifest.json" "$OUT/artifacts-manifest.json" 2>/dev/null || true
for f in matrix.json fallback.json bugs.json; do [ -f "$MATRIX_WORK/$f" ] && cp -f "$MATRIX_WORK/$f" "$OUT/$f"; done

if [ ${#FAILED[@]} -eq 0 ]; then VERDICT=pass; fi

if [ "$PACKAGE" -eq 1 ] && [ -d "$ARTIFACTS" ] && [ ${#FAILED[@]} -eq 0 ]; then
  T=$(nowms)
  if tar -C "$ARTIFACTS" -czf "$TARBALL" . >>"$LOG" 2>&1; then
    ( cd "$OUT" && sha256sum "$(basename "$TARBALL")" > "$(basename "$TARBALL").sha256" )
    emit "[PASS] selfhost-package  $(secs "$T")s  $(basename "$TARBALL")（$(du -h "$TARBALL" | cut -f1)）"
  else
    emit "[FAIL] selfhost-package（tar 失败：见 $LOG）"
    FAILED+=(package)
  fi
else
  emit "[SKIP] selfhost-package（--no-package 或无 artifacts）"
fi

D_TOTAL=$(secs "$START")
[ ${#FAILED[@]} -eq 0 ] && VERDICT=pass || VERDICT=fail

CI_OUT="$OUT" CI_LOG="$LOG" CI_VERDICT="$VERDICT" CI_HEAD="$HEAD_SHORT" \
CI_D_BUILD="$D_BUILD" CI_D_VERIFY="$D_VERIFY" CI_D_MATRIX="$D_MATRIX" CI_D_TOTAL="$D_TOTAL" \
CI_QUICK="$QUICK" CI_MATRIX="$MATRIX" CI_SAMPLES="$SAMPLES" CI_LINK_SAMPLES="$LINK_SAMPLES" \
CI_JOBS="$JOBS" CI_STAGE0="$STAGE0" CI_STATE_ROOT="$STATE_ROOT" CI_TARBALL="$([ -f "$TARBALL" ] && echo "$TARBALL")" \
CI_BASELINE="$BASELINE" CI_FAILED="${FAILED[*]:-}" \
python3 - <<'PY'
import datetime, hashlib, json, os, subprocess, sys

out = os.environ['CI_OUT']

def load(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()

def artifact(rel, path):
    if not path or not os.path.isfile(path):
        return None
    return dict(path=rel, bytes=os.path.getsize(path), sha256=sha256(path))

am = load(os.path.join(out, 'artifacts-manifest.json')) or {}
vj = load(os.path.join(out, 'verify.json')) or {}
th = load(os.path.join(out, 'thresholds.json')) or {}
mx = load(os.path.join(out, 'matrix.json')) or {}
fb = load(os.path.join(out, 'fallback.json')) or {}
bg = load(os.path.join(out, 'bugs.json')) or {}

vr = vj.get('results', {})
canon = vr.get('canonical_o0') or {}
e2e = vr.get('e2e_io') or {}
ms = mx.get('summary') or {}
fs = fb.get('summary') or {}
bs = bg.get('summary') or {}

m = {
    'schema': 'pyadamas-ci-selfhost/1',
    'tool': 'tools/ci_selfhost.sh',
    'docs': 'docs/arch/169-r73-ci-rollback.md',
    'at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
    'verdict': os.environ['CI_VERDICT'],
    'failed_steps': [s for s in os.environ['CI_FAILED'].split() if s],
    'git': {'head': os.environ['CI_HEAD']},
    'host': {'platform': sys.platform, 'machine': os.uname().machine, 'nproc': os.cpu_count()},
    'duration_s': {'total': int(os.environ['CI_D_TOTAL']), 'build': int(os.environ['CI_D_BUILD']),
                   'verify': int(os.environ['CI_D_VERIFY']), 'matrix': int(os.environ['CI_D_MATRIX'])},
    'config': {'verify': 'quick' if os.environ['CI_QUICK'] == '1' else 'full',
               'matrix': os.environ['CI_MATRIX'] == '1', 'jobs': int(os.environ['CI_JOBS']),
               'fallback_samples': int(os.environ['CI_SAMPLES']),
               'fallback_link_samples': int(os.environ['CI_LINK_SAMPLES']),
               'stage0': os.environ['CI_STAGE0'], 'state_root': os.environ['CI_STATE_ROOT']},
    'verify': {'ok': bool(vj.get('ok')),
               'canonical_o0': {'pass': canon.get('pass'), 'total': canon.get('total')},
               'e2e_io': {'pass': e2e.get('pass'), 'total': e2e.get('total')}},
    'matrix': {'total': ms.get('total'), 'stage0_accept': ms.get('stage0_accept'),
               'stage0_reject': ms.get('stage0_reject'), 'pa_accept': ms.get('pa_accept'),
               'pa_accept_rate': ms.get('pa_accept_rate'), 'pa_reject': ms.get('pa_reject'),
               'pa_link_fail': ms.get('pa_link_fail'), 'parity_same': ms.get('parity_same'),
               'parity_diff': ms.get('parity_diff'), 'p0_candidates': ms.get('p0_candidates'),
               'pa_canonical_accept': (ms.get('pa_accept') or 0) + (ms.get('pa_link_fail') or 0),
               'pa_canonical_accept_rate': (round(100.0 * ((ms.get('pa_accept') or 0) + (ms.get('pa_link_fail') or 0))
                                                  / ms['stage0_accept'], 2) if ms.get('stage0_accept') else None)},
    'fallback': {'samples': fs.get('samples'), 'pass_count': fs.get('pass_count'),
                 'fail_count': fs.get('fail_count'), 'all_stdout_same': fs.get('all_stdout_same'),
                 'all_rc_same': fs.get('all_rc_same'),
                 'wasted_ms': fs.get('wasted_ms')},
    'bugs': {'candidates': bs.get('candidates'), 'families': bs.get('families')},
    'thresholds': th,
    'artifacts': {
        'seed': (am.get('seed') or {}),
        'stage0': (am.get('stage0') or {}),
        'l5': (am.get('l5') or {}),
        'wrapper': (am.get('wrapper') or {}),
        'package': artifact(os.path.basename(os.environ['CI_TARBALL']), os.environ['CI_TARBALL']),
        'verify_json': artifact('verify.json', os.path.join(out, 'verify.json')),
        'matrix_json': artifact('matrix.json', os.path.join(out, 'matrix.json')),
        'thresholds_json': artifact('thresholds.json', os.path.join(out, 'thresholds.json')),
        'log': artifact('ci.log', os.path.join(out, 'ci.log')),
    },
    'baseline': {'path': os.environ['CI_BASELINE'],
                 'present': os.path.isfile(os.environ['CI_BASELINE']) and os.path.getsize(os.environ['CI_BASELINE']) > 0,
                 'sha256': sha256(os.environ['CI_BASELINE']) if os.path.isfile(os.environ['CI_BASELINE']) else None},
    'commands': {
        'build': 'bash tools/selfhost_switch.sh --build --stage0 <stage0> --root <state>',
        'verify': 'bash tools/selfhost_switch.sh --verify [--quick] --root <state>',
        'matrix': 'python3 tools/selfhost_fallback_matrix.py matrix|fallback|bugs --work <out>/matrix',
        'drill': 'bash tools/selfhost_rollback_drill.sh  # 回滚四层演练（发布前/按需）',
    },
}
tp = os.path.join(out, 'manifest.json')
tmp = tp + '.tmp'
with open(tmp, 'w', encoding='utf-8') as f:
    json.dump(m, f, ensure_ascii=False, indent=1); f.write(chr(10))
os.replace(tmp, tp)
print('artifact manifest: ' + tp)
if am:
    print('  seed sha256=%s... %sB' % ((am.get('seed') or {}).get('sha256', '?')[:16], (am.get('seed') or {}).get('bytes', '?')))
    print('  verify canonical -O0 %s/%s；e2e/io %s/%s' % (canon.get('pass'), canon.get('total'), e2e.get('pass'), e2e.get('total')))
if ms:
    print('  matrix pa_accept=%s/%s（%s%%）p0=%s' % (ms.get('pa_accept'), ms.get('stage0_accept'), ms.get('pa_accept_rate'), ms.get('p0_candidates')))
if fs:
    print('  fallback %s/%s pass' % (fs.get('pass_count'), fs.get('samples')))
PY

echo ""
echo "ci_selfhost: verdict=$VERDICT duration=${D_TOTAL}s"
echo "  日志      : $LOG"
echo "  manifest  : $OUT/manifest.json"
[ -f "$TARBALL" ] && echo "  artifact  : $TARBALL（$(du -h "$TARBALL" | cut -f1)）"
[ ${#FAILED[@]} -gt 0 ] && echo "  失败项    : ${FAILED[*]}"
[ "$VERDICT" = "pass" ] && exit 0 || exit 1
