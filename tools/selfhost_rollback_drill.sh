#!/usr/bin/env bash
# tools/selfhost_rollback_drill.sh —— 自举前端回滚四层演练（R73）
#
# 定位：把 R72/R73 的自举切换通道「真回退得回来」固化成可复跑演练，实跑并留证据；
#       不改 src/runtime/selfhost，不碰主树（状态/安装包/临时 git 仓库都在 --out 下）。
#
# 演练链：
#   [0/6] 前置：C++ stage0 / rt.o / 工具 / 用例；artifacts 缺失时先 selfhost_switch --build
#   [1/6] 安装双前端包：selfhost_switch.sh --install（bin/pyadamas 自举薄驱动 + bin/pyadamas-selfhost
#         + bin/pyadamas-stage0 + bin/rt.o + stdlib/ + manifest.json），含安装后冒烟
#   [2/6] oracle：用包内纯 C++ stage0（bin/pyadamas-stage0）跑同一批用例，记 stdout/rc（-O0 与默认 -O2）
#   [3/6] 强制自举失败 → 自动回退：PYADAMAS_SELFHOST_BIN 指到「退出 3」的坏 seed，包内 wrapper 必须
#         打印「自动回退」且输出 == oracle；PYADAMAS_NO_FALLBACK=1 必须 fail-closed（rc!=0，证明坏 seed
#         真被调用、回退不是假象）；另跑 PYADAMAS_FORCE_STAGE0=1（第 1 层）== oracle
#   [4/6] --enable / --disable（第 2 层）：current/env 生效 → current/bin/pyadamas 输出 == oracle；
#         --disable 后 current/env 消失、--status 回到「默认 C++ stage0」，输出仍 == oracle
#   [5/6] 换回 bin/pyadamas-stage0（第 3 层）：启动器直接换成 stage0 二进制，输出 == oracle；
#         演练后恢复 wrapper 并校验 sha
#   [6/6] revert 提交（第 4 层）：在 --out 下的临时 git 仓库提交「坏启动器」→ 跑失败 → git revert →
#         恢复的 wrapper sha256 == 已知 good sha，且输出 == oracle（演练不触碰主树 git）
#
# 证据产物（--out，默认 build/rollback-drill/run-<ts>）：
#   drill.txt / drill.json（逐层 PASS/FAIL + 耗时 + 逐用例明细）、cases.tsv / layers.tsv、
#   oracle/<case>/<level>/、install/（双前端包）、runs/（各层产物）、revert-repo/（临时 git 仓库）
#
# 口径/背景：docs/arch/169-r73-ci-rollback.md §4；通道设计：docs/arch/164-r72-selfhost-switch.md。
#
# 用法：
#   bash tools/selfhost_rollback_drill.sh                # 全量演练（artifacts 已有则复用，否则先 --build）
#   bash tools/selfhost_rollback_drill.sh --dry-run      # 只打印计划（零写盘、零构建）
#   bash tools/selfhost_rollback_drill.sh --root build/selfhost-switch --no-build
#
# 选项：
#   --out DIR        产物目录（默认 build/rollback-drill/run-<ts>）
#   --root DIR       selfhost 切换状态目录（默认 <out>/switch；要求未启用：无 current/env）
#   --stage0 PATH    C++ stage0（默认 PYADAMAS_STAGE0 → build/lead/pyadamas → 主树 build/lead/pyadamas）
#   --rt-o PATH      stage0 的 rt.o（默认 stage0 同目录 rt.o）
#   --cases LIST     用例名（空格分隔，tests/compiler/e2e_cases 下无 .py 后缀）
#   --no-build       artifacts 缺失时直接报错（默认自动 --build）
#   --no-failclosed  跳过 NO_FALLBACK fail-closed 断言
#   --dry-run        只打印计划，不写盘、不构建
#   -h, --help       帮助
#
# 退出码：0 全部层 PASS；1 某层 FAIL；2 环境/参数错误。
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TS=${DRILL_RUN:-$(date +%Y%m%d-%H%M%S)}
OUT="$ROOT/build/rollback-drill/run-$TS"
STATE_ROOT=""
STAGE0=${PYADAMAS_STAGE0:-}
RT_O=${BOOTSTRAP_RT_O:-}
CASES=${DRILL_CASES:-"arith_basic control_if func_basic rec_fact list_bubble_sort str_basic"}
CASES_SRC=$ROOT/tests/compiler/e2e_cases
NO_BUILD=0
FAILCLOSED=1
DRY_RUN=0

say() { printf '%s\n' "$*" | tee -a "${TRACE:-/dev/null}"; }
err() { echo "selfhost_rollback_drill: $*" >&2; }
die() { err "$*"; exit 2; }
nowms() { date +%s%3N; }
ms_since() { echo $(( $(nowms) - $1 )); }
sha() { sha256sum "$1" | cut -d' ' -f1; }

usage() {
  local end
  end=$(( $(grep -n '^set -uo pipefail' "$0" | head -1 | cut -d: -f1) - 1 ))
  sed -n "2,${end}p" "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --out) [ $# -ge 2 ] || die "--out 缺值"; OUT=$2; shift 2 ;;
    --root) [ $# -ge 2 ] || die "--root 缺值"; STATE_ROOT=$2; shift 2 ;;
    --stage0) [ $# -ge 2 ] || die "--stage0 缺值"; STAGE0=$2; shift 2 ;;
    --rt-o) [ $# -ge 2 ] || die "--rt-o 缺值"; RT_O=$2; shift 2 ;;
    --cases) [ $# -ge 2 ] || die "--cases 缺值"; CASES=$2; shift 2 ;;
    --no-build) NO_BUILD=1; shift ;;
    --no-failclosed) FAILCLOSED=0; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "未知参数 $1（--help 看用法）" ;;
  esac
done

case "$OUT" in /*) ;; *) OUT=$ROOT/$OUT ;; esac
[ -n "$STATE_ROOT" ] || STATE_ROOT=$OUT/switch
case "$STATE_ROOT" in /*) ;; *) STATE_ROOT=$ROOT/$STATE_ROOT ;; esac
case "$STAGE0" in "") ;; /*) ;; *) STAGE0=$ROOT/$STAGE0 ;; esac

# ── stage0 定位（与 selfhost_seed/switch 同口径）────────────────────
if [ -z "$STAGE0" ]; then
  if [ -x "$ROOT/build/lead/pyadamas" ]; then
    STAGE0=$ROOT/build/lead/pyadamas
  else
    common=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
    if [ -n "$common" ] && [ -x "$(cd "$common/.." && pwd)/build/lead/pyadamas" ]; then
      STAGE0="$(cd "$common/.." && pwd)/build/lead/pyadamas"
    fi
  fi
fi
[ -n "$RT_O" ] || RT_O=$([ -n "$STAGE0" ] && dirname "$STAGE0")/rt.o

SWITCH=$ROOT/tools/selfhost_switch.sh
ARTIFACTS=$STATE_ROOT/artifacts
INSTALL=$OUT/install
WRAPPER=$INSTALL/bin/pyadamas
STAGE0_BIN=$INSTALL/bin/pyadamas-stage0
SEED_BIN=$INSTALL/bin/pyadamas-selfhost
RT_BIN=$INSTALL/bin/rt.o
WORK=$OUT/work

plan() {
  say "selfhost_rollback_drill 计划（repo=$ROOT）"
  say "  stage0      : ${STAGE0:-<缺失>}"
  say "  rt.o        : ${RT_O:-<缺失>}"
  say "  out         : $OUT"
  say "  state root  : $STATE_ROOT（要求未启用：无 current/env）"
  say "  双前端包    : $INSTALL（selfhost_switch.sh --install）"
  say "  用例        : $CASES（tests/compiler/e2e_cases，每个跑 -O0 + 默认 -O2）"
  say "  [1/6] 安装双前端包 + 安装后冒烟"
  say "  [2/6] oracle = 包内纯 C++ stage0（bin/pyadamas-stage0）build/run 输出"
  say "  [3/6] 强制自举失败（坏 seed 退出 3）→ 自动回退输出 == oracle；NO_FALLBACK=1 fail-closed；FORCE_STAGE0=1"
  say "  [4/6] --enable → current/bin/pyadamas == oracle → --disable → 默认 stage0 且 current/env 消失"
  say "  [5/6] 启动器换回 bin/pyadamas-stage0 == oracle（演练后恢复 wrapper 并校验 sha）"
  say "  [6/6] 临时 git 仓库坏提交 → git revert → wrapper sha 恢复且输出 == oracle"
  say ""
  say "退出码：0 全部 PASS / 1 有层 FAIL / 2 环境参数错误；--dry-run 不写盘、不构建"
}
if [ "$DRY_RUN" -eq 1 ]; then plan; exit 0; fi

# ── 前置检查 ──────────────────────────────────────────────────────
for t in python3 as cc sha256sum cmp git timeout; do
  command -v "$t" >/dev/null 2>&1 || die "缺少工具: $t"
done
[ -f "$SWITCH" ] || die "缺少 tools/selfhost_switch.sh"
[ -d "$CASES_SRC" ] || die "缺少用例目录: $CASES_SRC"
for c in $CASES; do [ -f "$CASES_SRC/$c.py" ] || die "用例不存在: $CASES_SRC/$c.py"; done
if [ -e "$STATE_ROOT/current" ] || [ -e "$STATE_ROOT/env" ]; then
  die "state root 当前处于启用状态（$STATE_ROOT/current 或 env 存在）：先 --disable，或换 --root"
fi
mkdir -p "$OUT" "$WORK" "$(dirname "$STATE_ROOT")" "${TMPDIR:-$ROOT/build/tmp}" || die "无法创建产物目录: $OUT"
TRACE=$OUT/drill.stdout
: > "$TRACE"

# ── 环境净化（与 selfhost_seed.sh 同口径）──────────────────────────
CLEAN_ENV=()
while IFS= read -r kv; do
  case "$kv" in
    PYADAMAS_*=*) v=${kv%%=*}; CLEAN_ENV+=("-u" "$v"); unset "$v" ;;
  esac
done < <(env)
export TMPDIR="${TMPDIR:-$ROOT/build/tmp}"
export PYADAMAS_TEST_JOBS=${PYADAMAS_TEST_JOBS:-8}

LAYERS_TSV=$OUT/layers.tsv
CASES_TSV=$OUT/cases.tsv
: > "$LAYERS_TSV"; : > "$CASES_TSV"
TOTAL_FAIL=0
TOTAL_START=$(nowms)

layer() { # $1=id $2=title $3=pass $4=ms $5=detail
  local id=$1 title=$2 pass=$3 ms=$4 detail=${5:-}
  printf '%s\t%s\t%s\t%s\t%s\n' "$id" "$title" "$pass" "$ms" "$detail" >>"$LAYERS_TSV"
  if [ "$pass" = "1" ]; then
    say "[PASS] $id  ${ms}ms  $title  $detail"
  else
    TOTAL_FAIL=$((TOTAL_FAIL + 1))
    say "[FAIL] $id  ${ms}ms  $title  $detail"
  fi
}

# 逐用例断言：$1=layer $2=case $3=level $4=run_dir $5=oracle_dir $6=want
# want: eq（stdout+rc == oracle）/ eq_fallback（相等且 stderr 有自动回退）/ eq_nofallback（相等且无回退）
#       failclosed（rc!=0 且有「禁止回退」，且 stdout != oracle）
case_assert() {
  local layer=$1 case=$2 level=$3 d=$4 o=$5 want=$6
  local ok=1 detail="" d_rc o_rc
  d_rc=$(cat "$d/rc" 2>/dev/null || echo 999)
  o_rc=$(cat "$o/rc" 2>/dev/null || echo 998)
  case "$want" in
    eq|eq_fallback|eq_nofallback)
      cmp -s "$d/out" "$o/out" || { ok=0; detail="stdout 不同"; }
      [ "$d_rc" = "$o_rc" ] || { ok=0; detail="$detail rc $d_rc!=$o_rc"; }
      if [ "$ok" = "1" ] && [ "$want" = "eq_fallback" ] && ! grep -q "自动回退" "$d/err" 2>/dev/null; then
        ok=0; detail="未见自动回退"
      fi
      if [ "$ok" = "1" ] && [ "$want" = "eq_nofallback" ] && grep -q "自动回退" "$d/err" 2>/dev/null; then
        ok=0; detail="意外回退"
      fi
      ;;
    failclosed)
      [ "$d_rc" != "0" ] || { ok=0; detail="rc=0（应 fail-closed）"; }
      grep -q "禁止回退" "$d/err" 2>/dev/null || { ok=0; detail="$detail 未见「禁止回退」"; }
      if cmp -s "$d/out" "$o/out" 2>/dev/null; then ok=0; detail="$detail 输出却 == oracle（回退像被触发?）"; fi
      ;;
    *) ok=0; detail="未知断言 $want" ;;
  esac
  printf '%s\t%s\t%s\t%s\t%s\n' "$layer" "$case" "$level" "$ok" "$detail" >>"$CASES_TSV"
  [ "$ok" = "1" ] || err "  断言失败：layer=$layer case=$case level=$level $detail"
  return $((1 - ok))
}

# 跑一个用例：$1=run 目录 $2=bin/wrapper $3=档位(-O0 / default) $4=case $5...=额外 env KEY=VAL
run_case() {
  local d=$1 bin=$2 level=$3 case=$4; shift 4
  mkdir -p "$d"
  local args=(run)
  [ "$level" = "-O0" ] && args+=(-O0)
  args+=("$CASES_SRC/$case.py")
  ( cd "$WORK" && env "${CLEAN_ENV[@]}" TMPDIR="$TMPDIR" PYADAMAS_STDLIB="$INSTALL/stdlib" "$@" timeout 120 "$bin" "${args[@]}" >"$d/out" 2>"$d/err" )
  echo $? > "$d/rc"
}

# 批量跑并断言一层：$1=layer $2=bin $3=want $4...=额外 env
run_layer_cases() {
  local layer=$1 bin=$2 want=$3; shift 3
  local c lvl d o ok=1
  for c in $CASES; do
    for lvl in -O0 default; do
      d=$OUT/runs/$layer/$c/$lvl
      o=$OUT/oracle/$c/$lvl
      run_case "$d" "$bin" "$lvl" "$c" "$@"
      case_assert "$layer" "$c" "$lvl" "$d" "$o" "$want" || ok=0
    done
  done
  return $((1 - ok))
}

HEAD_SHORT=$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)
say "selfhost_rollback_drill：回滚四层演练（repo=$ROOT head=$HEAD_SHORT）"
say "  out=$OUT"
say "  state root=$STATE_ROOT"
say "  stage0=$STAGE0"
say "  用例=$CASES"
say ""

# ══════════════════════════════════════════════════════════════════════
# [0/6] 前置：artifacts
# ══════════════════════════════════════════════════════════════════════
if [ ! -f "$ARTIFACTS/manifest.json" ]; then
  if [ "$NO_BUILD" = "1" ]; then die "artifacts 未构建（$ARTIFACTS）：先 bash tools/selfhost_switch.sh --build，或去掉 --no-build"; fi
  say "[0/6] artifacts 缺失 → 先 selfhost_switch.sh --build（约 1 分钟）"
  if ! env "${CLEAN_ENV[@]}" bash "$SWITCH" --build --stage0 "$STAGE0" --rt-o "$RT_O" --root "$STATE_ROOT" >>"$OUT/build-artifacts.log" 2>&1; then
    die "seed 构建失败（日志 $OUT/build-artifacts.log）"
  fi
else
  say "[0/6] 复用已有 artifacts（$ARTIFACTS/manifest.json）"
fi
say ""

# ══════════════════════════════════════════════════════════════════════
# [1/6] 安装双前端包
# ══════════════════════════════════════════════════════════════════════
T=$(nowms)
INSTALL_OK=0
env "${CLEAN_ENV[@]}" bash "$SWITCH" --install "$INSTALL" --root "$STATE_ROOT" --force >>"$OUT/install.log" 2>&1 && INSTALL_OK=1
INSTALL_MS=$(ms_since "$T")
if [ "$INSTALL_OK" = "1" ]; then
  layer install "双前端包安装 + 安装后冒烟" 1 "$INSTALL_MS" "$(grep -m1 'RESULT' "$OUT/install.log" || true)"
else
  layer install "双前端包安装 + 安装后冒烟" 0 "$INSTALL_MS" "见 $OUT/install.log"
  say ""; say "RESULT: FAIL（安装失败，后续层跳过）"; exit 1
fi
for f in "$WRAPPER" "$SEED_BIN" "$STAGE0_BIN" "$RT_BIN" "$INSTALL/stdlib"; do
  [ -e "$f" ] || die "安装布局缺 $f"
done

# ══════════════════════════════════════════════════════════════════════
# [2/6] oracle：纯 C++ stage0
# ══════════════════════════════════════════════════════════════════════
T=$(nowms)
ORACLE_OK=1
for c in $CASES; do
  for lvl in -O0 default; do
    run_case "$OUT/oracle/$c/$lvl" "$STAGE0_BIN" "$lvl" "$c"
    [ "$(cat "$OUT/oracle/$c/$lvl/rc")" = "0" ] || { ORACLE_OK=0; err "oracle 运行失败：$c $lvl rc=$(cat "$OUT/oracle/$c/$lvl/rc")"; }
  done
done
ORACLE_MS=$(ms_since "$T")
if [ "$ORACLE_OK" = "1" ]; then
  layer oracle "纯 stage0 oracle（$(echo $CASES | wc -w) 用例 × -O0/-O2）" 1 "$ORACLE_MS" "stdout/rc 基准已记录"
else
  layer oracle "纯 stage0 oracle" 0 "$ORACLE_MS" "见 $OUT/oracle"
  say ""; say "RESULT: FAIL（oracle 失败，后续层跳过）"; exit 1
fi

# ══════════════════════════════════════════════════════════════════════
# [3/6] 自举正常路径接管 / 强制自举失败 → 自动回退 / fail-closed / 第 1 层
# ══════════════════════════════════════════════════════════════════════
T=$(nowms)
NORMAL_OK=1
NORMAL_HIT=0
NF=$(echo $CASES | wc -w)
for c in $CASES; do
  for lvl in -O0 default; do
    d=$OUT/runs/normal-selfhost/$c/$lvl
    run_case "$d" "$WRAPPER" "$lvl" "$c"
    if [ "$lvl" = "-O0" ]; then
      want=eq_nofallback
      grep -q "自动回退" "$d/err" 2>/dev/null || NORMAL_HIT=$((NORMAL_HIT + 1))
    else
      want=eq
    fi
    case_assert normal-selfhost "$c" "$lvl" "$d" "$OUT/oracle/$c/$lvl" "$want" || NORMAL_OK=0
  done
done
if [ "$NORMAL_OK" = "1" ] && [ "$NORMAL_HIT" -eq "$NF" ]; then
  layer selfhost-normal "自举路径正常接管（-O0 ${NORMAL_HIT}/${NF} 无回退，默认 -O2 输出亦一致）" 1 "$(ms_since "$T")" "输出 == oracle"
else
  layer selfhost-normal "自举路径正常接管" 0 "$(ms_since "$T")" "接管 ${NORMAL_HIT}/${NF}；见 runs/normal-selfhost"
fi

# 坏 seed：canonical 直接退出 3（模拟自举崩溃/拒绝），wrapper 必须自动回退 stage0
BADSEED=$WORK/bad-selfhost.sh
printf '#!/bin/sh\nexit 3\n' > "$BADSEED"; chmod +x "$BADSEED"
T=$(nowms)
FORCE_FAIL_OK=1
for c in $CASES; do
  d=$OUT/runs/forced-fail-fallback/$c/-O0
  run_case "$d" "$WRAPPER" "-O0" "$c" PYADAMAS_SELFHOST_BIN="$BADSEED"
  case_assert forced-fail-fallback "$c" -O0 "$d" "$OUT/oracle/$c/-O0" eq_fallback || FORCE_FAIL_OK=0
done
FORCE_MS=$(ms_since "$T")
if [ "$FORCE_FAIL_OK" = "1" ]; then
  layer forced-fail-fallback "坏 seed 退出 3 → 自动回退，输出（stdout+rc）== 纯 stage0" 1 "$FORCE_MS" "$NF 用例"
else
  layer forced-fail-fallback "坏 seed 退出 3 → 自动回退" 0 "$FORCE_MS" "见 runs/forced-fail-fallback"
fi

BAD_RC=0
if [ "$FAILCLOSED" = "1" ]; then
  T=$(nowms)
  FC_OK=1
  for c in $CASES; do
    d=$OUT/runs/failclosed/$c/-O0
    run_case "$d" "$WRAPPER" "-O0" "$c" PYADAMAS_SELFHOST_BIN="$BADSEED" PYADAMAS_NO_FALLBACK=1
    case_assert failclosed "$c" -O0 "$d" "$OUT/oracle/$c/-O0" failclosed || FC_OK=0
  done
  if [ "$FC_OK" = "1" ]; then
    layer failclosed "NO_FALLBACK=1 + 坏 seed：fail-closed（rc!=0 且「禁止回退」）→ 证明坏 seed 真被调用" 1 "$(ms_since "$T")" "$NF 用例"
  else
    layer failclosed "NO_FALLBACK=1 fail-closed" 0 "$(ms_since "$T")" "见 runs/failclosed"
  fi
fi

T=$(nowms)
if run_layer_cases force-stage0 "$WRAPPER" eq_nofallback PYADAMAS_FORCE_STAGE0=1; then
  layer layer1-force-stage0 "PYADAMAS_FORCE_STAGE0=1（第 1 层：强制 stage0）" 1 "$(ms_since "$T")" "输出 == oracle，无回退"
else
  layer layer1-force-stage0 "PYADAMAS_FORCE_STAGE0=1" 0 "$(ms_since "$T")" "见 runs/force-stage0"
fi

# ══════════════════════════════════════════════════════════════════════
# [4/6] 第 2 层：--enable / --disable
# ══════════════════════════════════════════════════════════════════════
T=$(nowms)
EN_OK=1
env "${CLEAN_ENV[@]}" bash "$SWITCH" --enable --root "$STATE_ROOT" >>"$OUT/enable.log" 2>&1 || EN_OK=0
if [ "$EN_OK" = "1" ]; then
  [ -L "$STATE_ROOT/current" ] || { EN_OK=0; err "--enable 后 current 不存在"; }
  [ -f "$STATE_ROOT/env" ] || { EN_OK=0; err "--enable 后 env 不存在"; }
  env "${CLEAN_ENV[@]}" bash "$SWITCH" --status --root "$STATE_ROOT" > "$OUT/status-enabled.txt" 2>&1 || EN_OK=0
  grep -q "已启用" "$OUT/status-enabled.txt" || { EN_OK=0; err "--status 未显示已启用"; }
  CUR_BIN=$STATE_ROOT/current/bin/pyadamas
  for c in $CASES; do
    d=$OUT/runs/enabled/$c/-O0
    run_case "$d" "$CUR_BIN" "-O0" "$c"
    case_assert enabled "$c" -O0 "$d" "$OUT/oracle/$c/-O0" eq || EN_OK=0
  done
fi
EN_MS=$(ms_since "$T")
if [ "$EN_OK" = "1" ]; then
  layer layer2-enable "--enable：current/env 生效，current/bin/pyadamas 输出 == oracle" 1 "$EN_MS" "status=已启用"
else
  layer layer2-enable "--enable" 0 "$EN_MS" "见 enable.log/status-enabled.txt"
fi

T=$(nowms)
DIS_OK=1
env "${CLEAN_ENV[@]}" bash "$SWITCH" --disable --root "$STATE_ROOT" >>"$OUT/disable.log" 2>&1 || DIS_OK=0
if [ "$DIS_OK" = "1" ]; then
  [ ! -e "$STATE_ROOT/current" ] || { DIS_OK=0; err "--disable 后 current 仍在"; }
  [ ! -e "$STATE_ROOT/env" ] || { DIS_OK=0; err "--disable 后 env 仍在"; }
  env "${CLEAN_ENV[@]}" bash "$SWITCH" --status --root "$STATE_ROOT" > "$OUT/status-disabled.txt" 2>&1 || DIS_OK=0
  grep -q "默认 C++ stage0" "$OUT/status-disabled.txt" || { DIS_OK=0; err "--status 未回到默认 C++ stage0"; }
  for c in $CASES; do
    d=$OUT/runs/disabled/$c/-O0
    run_case "$d" "$STAGE0_BIN" "-O0" "$c"
    case_assert disabled "$c" -O0 "$d" "$OUT/oracle/$c/-O0" eq || DIS_OK=0
  done
fi
if [ "$DIS_OK" = "1" ]; then
  layer layer2-disable "--disable：current/env 删除、默认回 stage0、输出 == oracle" 1 "$(ms_since "$T")" "status=默认 C++ stage0"
else
  layer layer2-disable "--disable" 0 "$(ms_since "$T")" "见 disable.log/status-disabled.txt"
fi

# ══════════════════════════════════════════════════════════════════════
# [5/6] 第 3 层：启动器换回 bin/pyadamas-stage0
# ══════════════════════════════════════════════════════════════════════
T=$(nowms)
SW_OK=1
cp -f "$WRAPPER" "$WORK/pyadamas.wrapper.bak" || die "无法备份 wrapper"
WRAPPER_SHA=$(sha "$WRAPPER")
cp -f "$STAGE0_BIN" "$WRAPPER" || die "无法替换启动器为 stage0"
chmod +x "$WRAPPER"
[ "$(sha "$WRAPPER")" = "$(sha "$STAGE0_BIN")" ] || { SW_OK=0; err "替换后 launcher sha != stage0 sha"; }
for c in $CASES; do
  d=$OUT/runs/stage0-launcher/$c/-O0
  run_case "$d" "$WRAPPER" "-O0" "$c"
  case_assert stage0-launcher "$c" -O0 "$d" "$OUT/oracle/$c/-O0" eq || SW_OK=0
done
cp -f "$WORK/pyadamas.wrapper.bak" "$WRAPPER" && chmod +x "$WRAPPER"
[ "$(sha "$WRAPPER")" = "$WRAPPER_SHA" ] || { SW_OK=0; err "wrapper 恢复 sha 不一致"; }
if [ "$SW_OK" = "1" ]; then
  layer layer3-stage0-binary "启动器换回 bin/pyadamas-stage0：输出 == oracle；已恢复 wrapper（sha 一致）" 1 "$(ms_since "$T")" "launcher=stage0"
else
  layer layer3-stage0-binary "启动器换回 bin/pyadamas-stage0" 0 "$(ms_since "$T")" "见 runs/stage0-launcher"
fi

# ══════════════════════════════════════════════════════════════════════
# [6/6] 第 4 层：revert 提交（临时 git 仓库，不触碰主树）
# ══════════════════════════════════════════════════════════════════════
T=$(nowms)
REPO=$OUT/revert-repo
RV_OK=1
rm -rf "$REPO"; mkdir -p "$REPO/tools"
cp -f "$WORK/pyadamas.wrapper.bak" "$REPO/tools/pyadamas_selfhost.sh"
GOOD_SHA=$(sha "$REPO/tools/pyadamas_selfhost.sh")
if ! (
  cd "$REPO" &&
  git init -q &&
  git -c user.email=drill@example.invalid -c user.name=drill add tools/pyadamas_selfhost.sh &&
  git -c user.email=drill@example.invalid -c user.name=drill commit -q -m "good: selfhost launcher" &&
  printf '#!/bin/sh\n# bad commit: launcher broken\nexit 9\n' > tools/pyadamas_selfhost.sh &&
  git -c user.email=drill@example.invalid -c user.name=drill add tools/pyadamas_selfhost.sh &&
  git -c user.email=drill@example.invalid -c user.name=drill commit -q -m "bad: break launcher"
) >>"$OUT/revert.log" 2>&1; then RV_OK=0; err "临时仓库构建失败"; fi
if [ "$RV_OK" = "1" ]; then
  ( cd "$WORK" && env "${CLEAN_ENV[@]}" TMPDIR="$TMPDIR" timeout 60 bash "$REPO/tools/pyadamas_selfhost.sh" run -O0 "$CASES_SRC/arith_basic.py" >"$WORK/revert-bad.out" 2>"$WORK/revert-bad.err" )
  BAD_RC=$?
  [ "$BAD_RC" != "0" ] || { RV_OK=0; err "坏提交启动器 rc=0（应失败）"; }
  if ! ( cd "$REPO" && git -c user.email=drill@example.invalid -c user.name=drill revert --no-edit HEAD ) >>"$OUT/revert.log" 2>&1; then
    RV_OK=0; err "git revert 失败"
  fi
  [ "$(sha "$REPO/tools/pyadamas_selfhost.sh")" = "$GOOD_SHA" ] || { RV_OK=0; err "revert 后 wrapper sha != good sha"; }
  for c in $CASES; do
    d=$OUT/runs/revert/$c/-O0
    mkdir -p "$d"
    ( cd "$WORK" && env "${CLEAN_ENV[@]}" TMPDIR="$TMPDIR" PYADAMAS_STDLIB="$INSTALL/stdlib" \
        PYADAMAS_SELFHOST_BIN="$SEED_BIN" PYADAMAS_STAGE0_BIN="$STAGE0_BIN" PYADAMAS_RT_O="$RT_BIN" \
        timeout 120 bash "$REPO/tools/pyadamas_selfhost.sh" run -O0 "$CASES_SRC/$c.py" >"$d/out" 2>"$d/err" )
    echo $? > "$d/rc"
    case_assert revert "$c" -O0 "$d" "$OUT/oracle/$c/-O0" eq || RV_OK=0
  done
fi
if [ "$RV_OK" = "1" ]; then
  layer layer4-revert-commit "revert 提交：坏启动器 rc=$BAD_RC → revert 后 sha 恢复且输出 == oracle" 1 "$(ms_since "$T")" "临时仓库 $REPO"
else
  layer layer4-revert-commit "revert 提交" 0 "$(ms_since "$T")" "见 revert.log"
fi

# ══════════════════════════════════════════════════════════════════════
# 汇总：drill.txt + drill.json
# ══════════════════════════════════════════════════════════════════════
DRILL_TOTAL_MS=$(ms_since "$TOTAL_START")
VERDICT=fail; [ "$TOTAL_FAIL" -eq 0 ] && VERDICT=pass

DRILL_OUT="$OUT" DRILL_VERDICT="$VERDICT" DRILL_FAIL="$TOTAL_FAIL" DRILL_MS="$DRILL_TOTAL_MS" \
DRILL_HEAD="$HEAD_SHORT" DRILL_STAGE0="$STAGE0" DRILL_CASES="$CASES" DRILL_STATE_ROOT="$STATE_ROOT" \
python3 - <<'PY'
import datetime, hashlib, json, os

out = os.environ['DRILL_OUT']

def rows(path, n):
    rs = []
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                p = line.rstrip(chr(10)).split(chr(9))
                if len(p) >= n:
                    rs.append(p)
    except OSError:
        pass
    return rs

layers = [dict(id=r[0], title=r[1], pass_=r[2] == '1', ms=int(r[3] or 0), detail=r[4] if len(r) > 4 else '')
          for r in rows(os.path.join(out, 'layers.tsv'), 4)]
cases = [dict(layer=r[0], case=r[1], level=r[2], pass_=r[3] == '1', detail=r[4] if len(r) > 4 else '')
         for r in rows(os.path.join(out, 'cases.tsv'), 4)]

def sha(path):
    if not os.path.isfile(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()

am = {}
try:
    am = json.load(open(os.path.join(os.environ['DRILL_STATE_ROOT'], 'artifacts', 'manifest.json'), encoding='utf-8'))
except Exception:
    pass

report = dict(
    schema='pyadamas-selfhost-rollback-drill/1',
    tool='tools/selfhost_rollback_drill.sh',
    docs='docs/arch/169-r73-ci-rollback.md',
    at=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
    git={'head': os.environ['DRILL_HEAD']},
    verdict=os.environ['DRILL_VERDICT'],
    failed_layers=int(os.environ['DRILL_FAIL']),
    duration_ms=int(os.environ['DRILL_MS']),
    cases=os.environ['DRILL_CASES'].split(),
    stage0=os.environ['DRILL_STAGE0'],
    seed={'sha256': (am.get('seed') or {}).get('sha256'),
          'bytes': (am.get('seed') or {}).get('bytes')},
    layers=layers,
    case_assertions=cases,
    install={'bin/pyadamas': sha(os.path.join(out, 'install', 'bin', 'pyadamas')),
             'bin/pyadamas-selfhost': sha(os.path.join(out, 'install', 'bin', 'pyadamas-selfhost')),
             'bin/pyadamas-stage0': sha(os.path.join(out, 'install', 'bin', 'pyadamas-stage0')),
             'bin/rt.o': sha(os.path.join(out, 'install', 'bin', 'rt.o'))},
)
with open(os.path.join(out, 'drill.json'), 'w', encoding='utf-8') as f:
    json.dump(report, f, ensure_ascii=False, indent=1); f.write(chr(10))

lines = ['selfhost 回滚四层演练（%s）' % report['at'],
         '  head=%s  verdict=%s  duration=%.1fs  seed=%s' % (
             report['git']['head'], report['verdict'], report['duration_ms'] / 1000.0,
             (report['seed'].get('sha256') or '?')[:16]),
         '']
for L in layers:
    lines.append('%s %-22s %6dms  %s%s' % ('PASS' if L['pass_'] else 'FAIL', L['id'], L['ms'], L['title'],
                                           '  [' + L['detail'] + ']' if L['detail'] else ''))
lines.append('')
lines.append('逐用例断言：%d 条，失败 %d 条' % (len(cases), sum(1 for c in cases if not c['pass_'])))
for c in cases:
    lines.append('  %s %-22s %-16s %-8s %s' % ('PASS' if c['pass_'] else 'FAIL', c['layer'], c['case'], c['level'], c['detail']))
txt = chr(10).join(lines) + chr(10)
with open(os.path.join(out, 'drill.txt'), 'w', encoding='utf-8') as f:
    f.write(txt)
print(txt)
PY

echo ""
echo "selfhost_rollback_drill: verdict=$VERDICT duration=${DRILL_TOTAL_MS}ms"
echo "  证据: $OUT/drill.txt / $OUT/drill.json / $OUT/cases.tsv"
[ "$VERDICT" = "pass" ] && exit 0 || exit 1
