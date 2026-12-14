#!/usr/bin/env bash
# tools/pyadamas_selfhost.sh —— 自举编译器薄驱动 + 自动回退 C++ stage0（R72 切换 Phase 1/2）
#
# 口径/背景：docs/arch/164-r72-selfhost-switch.md、docs/arch/162-r71-selfhost-switch-plan.md。
# 本脚本**不改**自举编译器行为：它只做「CLI 映射 + as/cc 链接 + 失败回退」，
# 自举编译器（seed）本身仍是 tools/selfhost_seed.sh 用 C++ stage0 从 L5 拼合源构建的二进制。
#
# 路由（先自举、失败回退）：
#   build [-O0|-O2] [-o OUT] <src>      自举：seed canonical 发 .s -> as+cc(rt.o) -> OUT（-O1/-O3 回退）
#   run   [-O0|-O2] [-o OUT] <src> [-- a...]  自举：同上产物直接运行（stdout/rc 与 stage0 一致）
#   asm   [-O0|-O2] <src>               自举：seed canonical 发 .s 到 stdout（默认档 -O2 与 stage0 同）
#   check <src>                         自举：seed 规范化 check（rc 0 接受）；拒绝时回退 stage0 定论
#   deps / tokens / ast / types / ir / cdecl / resolve -> 一律回退 C++ stage0
#
# 回退触发：自举二进制缺失、模式/选项不在自举子集、seed 返回非 0（不支持/拒绝/崩溃）、
#           as/cc/rt.o 缺失、链接失败；显式严格模式还检查参考汇编一致性。
#           回退时 stderr 打一行说明（PYADAMAS_NO_FALLBACK=1 关闭回退）。
#
# 用法：
#   tools/pyadamas_selfhost.sh <mode> [选项] <file.py> [-- 程序参数...]
#   PYADAMAS_FORCE_STAGE0=1 tools/pyadamas_selfhost.sh ...   # 强制 stage0（A/B 对照）
#   PYADAMAS_NO_FALLBACK=1  tools/pyadamas_selfhost.sh ...   # 关闭自动回退（只看自举结果）
#
# 二进制定位（先 env、后脚本同级/仓库 build 状态目录）：
#   PYADAMAS_SELFHOST_BIN  自举二进制（seed）
#   PYADAMAS_STAGE0_BIN    C++ stage0
#   PYADAMAS_RT_O          自举产物链接用的 rt.o
#   安装布局（<dir>/bin/pyadamas + bin/pyadamas-selfhost + bin/pyadamas-stage0 + bin/rt.o
#            + <dir>/stdlib）：按脚本所在目录解析，安装后可直接用。
#   开发布局：<repo>/build/selfhost-switch/current/bin/*（tools/selfhost_switch.sh --enable 生成），
#            回退到 <repo>/build/seed/seed + <repo>/build/lead/pyadamas。
#
# 退出码：与 stage0 同义（build 成功 0 / 编译失败 1 / 用法错 2）；run 返回被运行程序 rc。
set -u

SELF=$(readlink -f "$0" 2>/dev/null || echo "$0")
SELF_DIR=$(cd "$(dirname "$SELF")" && pwd)
ROOT=$(cd "$SELF_DIR/.." && pwd)
ORIG=("$@")
MODE=""
MODES=" tokens ast check types ir asm build run deps cdecl resolve "

note() { echo "pyadamas_selfhost: $*" >&2; }

# ---- 参数扫描：找 mode（跳过消费值的选项，避免把 -o run 的值当 mode）----
find_mode() {
  local i=1 n=$# a
  while [ "$i" -le "$n" ]; do
    eval "a=\${$i}"
    case "$a" in
      --) break ;;
      -o|--out|--module-map|--manifest|--link|-I) i=$((i + 2)); continue ;;
    esac
    case "$MODES" in
      *" $a "*) MODE=$a; return 0 ;;
    esac
    i=$((i + 1))
  done
  return 0
}
find_mode "$@"

is_installed_layout() { [ -x "$SELF_DIR/pyadamas-stage0" ] || [ -x "$SELF_DIR/pyadamas-selfhost" ]; }

resolve_bins() {
  SELFHOST_BIN=""
  if [ -n "${PYADAMAS_SELFHOST_BIN:-}" ] && [ -x "${PYADAMAS_SELFHOST_BIN}" ]; then
    SELFHOST_BIN=$PYADAMAS_SELFHOST_BIN
  elif [ -x "$SELF_DIR/pyadamas-selfhost" ]; then
    SELFHOST_BIN="$SELF_DIR/pyadamas-selfhost"
  elif [ -x "$ROOT/build/selfhost-switch/current/bin/pyadamas-selfhost" ]; then
    SELFHOST_BIN="$ROOT/build/selfhost-switch/current/bin/pyadamas-selfhost"
  elif [ -x "$ROOT/build/selfhost-switch/artifacts/bin/pyadamas-selfhost" ]; then
    SELFHOST_BIN="$ROOT/build/selfhost-switch/artifacts/bin/pyadamas-selfhost"
  elif [ -x "$ROOT/build/seed/seed" ]; then
    SELFHOST_BIN="$ROOT/build/seed/seed"
  fi

  STAGE0_BIN=""
  if [ -n "${PYADAMAS_STAGE0_BIN:-}" ] && [ -x "${PYADAMAS_STAGE0_BIN}" ]; then
    STAGE0_BIN=$PYADAMAS_STAGE0_BIN
  elif [ -x "$SELF_DIR/pyadamas-stage0" ]; then
    STAGE0_BIN="$SELF_DIR/pyadamas-stage0"
  elif [ -x "$ROOT/build/selfhost-switch/current/bin/pyadamas-stage0" ]; then
    STAGE0_BIN="$ROOT/build/selfhost-switch/current/bin/pyadamas-stage0"
  elif [ -x "$ROOT/build/selfhost-switch/artifacts/bin/pyadamas-stage0" ]; then
    STAGE0_BIN="$ROOT/build/selfhost-switch/artifacts/bin/pyadamas-stage0"
  elif [ -x "$ROOT/build/lead/pyadamas" ]; then
    STAGE0_BIN="$ROOT/build/lead/pyadamas"
  else
    local common
    common=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
    if [ -n "$common" ] && [ -x "$(cd "$common/.." && pwd)/build/lead/pyadamas" ]; then
      STAGE0_BIN="$(cd "$common/.." && pwd)/build/lead/pyadamas"
    fi
  fi

  RT_O=""
  if [ -n "${PYADAMAS_RT_O:-}" ] && [ -f "${PYADAMAS_RT_O}" ]; then
    RT_O=$PYADAMAS_RT_O
  elif [ -f "$SELF_DIR/rt.o" ]; then
    RT_O="$SELF_DIR/rt.o"
  elif [ -f "$ROOT/build/selfhost-switch/current/bin/rt.o" ]; then
    RT_O="$ROOT/build/selfhost-switch/current/bin/rt.o"
  elif [ -f "$ROOT/build/selfhost-switch/artifacts/bin/rt.o" ]; then
    RT_O="$ROOT/build/selfhost-switch/artifacts/bin/rt.o"
  elif [ -n "$STAGE0_BIN" ] && [ -f "$(dirname "$STAGE0_BIN")/rt.o" ]; then
    RT_O="$(dirname "$STAGE0_BIN")/rt.o"
  fi
}
resolve_bins

# 安装布局自带 stdlib：只在用户没显式指定 PYADAMAS_STDLIB 时补上（stage0 回退侧使用，
# 让发布包不依赖构建机上的编译期 stdlib 路径）。
if [ -z "${PYADAMAS_STDLIB:-}" ] && is_installed_layout && [ -d "$ROOT/stdlib" ]; then
  export PYADAMAS_STDLIB="$ROOT/stdlib"
fi

stage0_available() { [ -n "$STAGE0_BIN" ] && [ -x "$STAGE0_BIN" ]; }

TMP=""
cleanup() {
  if [ -n "$TMP" ]; then rm -rf -- "$TMP"; TMP=""; fi
}
trap cleanup EXIT

fallback() {   # $1=reason $2=自举失败 rc（2=未尝试/不支持）
  local reason=$1 shrc=${2:-2}
  if [ "${PYADAMAS_NO_FALLBACK:-0}" = "1" ]; then
    note "自举路径不可用（$reason），且 PYADAMAS_NO_FALLBACK=1 禁止回退"
    exit "$shrc"
  fi
  if stage0_available; then
    # exec 不会运行 EXIT trap；先回收本次失败构建的私有目录。
    cleanup
    note "自举路径不可用（$reason）→ 自动回退 C++ stage0（PYADAMAS_NO_FALLBACK=1 可关闭；PYADAMAS_FORCE_STAGE0=1 可直达）"
    exec "$STAGE0_BIN" "${ORIG[@]}"
  fi
  note "自举路径不可用（$reason），且找不到 C++ stage0（检查 PYADAMAS_STAGE0_BIN / build/lead/pyadamas）"
  exit "$shrc"
}

force_stage0() {
  if stage0_available; then
    exec "$STAGE0_BIN" "${ORIG[@]}"
  fi
  note "PYADAMAS_FORCE_STAGE0=1 但找不到 C++ stage0（检查 PYADAMAS_STAGE0_BIN / build/lead/pyadamas）"
  exit 2
}

usage() {
  cat <<'USAGE'
pyadamas_selfhost —— 自举编译器薄驱动 + 自动回退 C++ stage0（R72）

用法: tools/pyadamas_selfhost.sh <mode> [选项] <file.py> [-- 程序参数...]

自举路径（-O0/-O2 且 seed 接受）：
  build [-O0|-O2] [-o OUT] <src>        发射 canonical asm -> as+cc(rt.o) -> OUT
  run   [-O0|-O2] [-o OUT] <src> [-- a...]  同上产物直接运行
  asm   [-O0|-O2] <src>                 canonical asm 到 stdout（默认 -O2，与 stage0 同）
  check <src>                           seed 规范化 check（拒绝时回退 stage0 定论）

其它 mode（deps/tokens/ast/types/ir/cdecl/resolve）与 -O1/-O3 构建一律回退 C++ stage0。
默认档：stage0 build/run/asm 默认 -O2，因此自举路径也支持 -O2（发 pa -O2 canonical asm）。

环境变量：
  PYADAMAS_SELFHOST_BIN  自举二进制（默认 build/selfhost-switch/current/bin/pyadamas-selfhost）
  PYADAMAS_STAGE0_BIN    C++ stage0（默认 build/selfhost-switch/current/bin/pyadamas-stage0）
  PYADAMAS_RT_O          自举产物链接用的 rt.o（默认自举二进制同目录 rt.o）
  PYADAMAS_NO_FALLBACK=1 关闭自动回退（自举失败直接返回）
  PYADAMAS_FORCE_STAGE0=1 强制 stage0（不做自举尝试）
  PYADAMAS_SELFHOST=0    同 PYADAMAS_FORCE_STAGE0=1
  PYADAMAS_SELFHOST_STRICT=1 启用旧的逐字节检查（默认直接使用种子构建链）
  PYADAMAS_SELFHOST_UNGATED=1 兼容旧的无对拍选择；与 STRICT 同设时以 STRICT 为准

退出码：与 stage0 同义；run 返回被运行程序 rc。
USAGE
}

case "${1:-}" in
  -h|--help|help) usage; exit 0 ;;
  -V|--version)
    # 版本号是单一事实来源（C++ stage0 的 deps/CMake），自举二进制没有独立版本；
    # 直接透传给 stage0，不打印「回退」说明（这不是失败路径）。
    if stage0_available; then exec "$STAGE0_BIN" "${ORIG[@]}"; fi
    echo "pyadamas-selfhost（无 C++ stage0 可查询版本；用 manifest.json 的 seed/stage0 sha 追溯）" >&2
    exit 2 ;;
esac

if [ $# -eq 0 ]; then
  # 裸调用：stage0 会打印 usage（rc=2）。透传以保持逐字节一致，不打印回退说明。
  if stage0_available; then exec "$STAGE0_BIN"; fi
  usage; exit 2
fi

if [ "${PYADAMAS_FORCE_STAGE0:-0}" = "1" ] || [ "${PYADAMAS_SELFHOST:-1}" = "0" ]; then
  force_stage0
fi

# 无 mode（含 --version / 裸调用）：全部交给 stage0，语义完全一致。
if [ -z "$MODE" ]; then
  fallback "未识别模式（交给 stage0 全量解析）" 2
fi

# 只有这 4 个 mode 有自举路径；其余直接回退。
case "$MODE" in
  build|run|asm|check) ;;
  *) fallback "mode=$MODE 自举未实现" 2 ;;
esac

[ -n "$SELFHOST_BIN" ] || fallback "找不到自举二进制（PYADAMAS_SELFHOST_BIN / build/selfhost-switch / build/seed/seed）" 2

# 剥掉第一个 mode 参数，其余交给自举子集解析器。
ARGS=()
done_mode=0
for a in "$@"; do
  if [ "$done_mode" = "0" ] && [ "$a" = "$MODE" ]; then done_mode=1; continue; fi
  ARGS+=("$a")
done

OPTLEVEL=2
SRC=""
OUT=""
PROG_ARGS=()
BAD=""
SEEN_DD=0
parse_selfhost_args() {
  local i=1 n=$# a
  while [ "$i" -le "$n" ]; do
    eval "a=\${$i}"
    case "$a" in
      --)
        SEEN_DD=1
        i=$((i + 1))
        while [ "$i" -le "$n" ]; do eval "PROG_ARGS+=(\"\${$i}\")"; i=$((i + 1)); done
        return 0 ;;
      -O0) OPTLEVEL=0; i=$((i + 1)); continue ;;
      -O1) OPTLEVEL=1; i=$((i + 1)); continue ;;
      -O2) OPTLEVEL=2; i=$((i + 1)); continue ;;
      -O3) OPTLEVEL=3; i=$((i + 1)); continue ;;
      --rebuild) i=$((i + 1)); continue ;;
      -o|--out)
        if [ $((i + 1)) -le "$n" ]; then eval "OUT=\${$((i + 1))}"; else BAD="缺少 $a 的值"; fi
        i=$((i + 2)); continue ;;
      --out=*) OUT=${a#--out=}; i=$((i + 1)); continue ;;
    esac
    case "$a" in
      -*) BAD="不支持的自举选项 $a"; return 0 ;;
    esac
    if [ -z "$SRC" ]; then SRC=$a; else BAD="多余的输入 $a"; return 0; fi
    i=$((i + 1))
  done
}
parse_selfhost_args "${ARGS[@]}"

note_unsupported() { fallback "mode=$MODE 自举子集不支持：$1" 2; }
[ -z "$BAD" ] || note_unsupported "$BAD"
if [ "$SEEN_DD" = "1" ] && [ "$MODE" != "run" ]; then note_unsupported "只有 run 支持 -- 之后的程序参数"; fi
if [ "$MODE" = "build" ] || [ "$MODE" = "run" ] || [ "$MODE" = "asm" ]; then
  case "$OPTLEVEL" in
    0|2) ;;
    *) note_unsupported "自举只支持 -O0/-O2（请求 -O$OPTLEVEL；pa -O1/-O3 管线未实现）" ;;
  esac
fi
if [ "$MODE" = "asm" ] || [ "$MODE" = "check" ]; then
  [ -z "$OUT" ] || note_unsupported "$MODE 不接受 -o"
fi
[ -n "$SRC" ] || note_unsupported "缺少输入文件"
case "$SRC" in /*) SRC_ABS=$SRC ;; *) SRC_ABS=$PWD/$SRC ;; esac
[ -f "$SRC_ABS" ] || fallback "输入不存在：$SRC" 2

# ---- 自举路径 ----

first_err() {
  local f=$1 ln
  ln=$(grep -v "^Traceback (most recent call last):" "$f" 2>/dev/null | grep -v "^  File " 2>/dev/null | grep -v "^ " | tail -1)
  if [ -z "$ln" ]; then ln=$(tail -1 "$f" 2>/dev/null); fi
  printf "%s" "$ln" | cut -c1-240
}

if [ "$MODE" = "check" ] && ! stage0_available; then
  exec "$SELFHOST_BIN" check "-O$OPTLEVEL" "$SRC_ABS"
fi
if [ "$MODE" = "check" ]; then
  TMP=$(mktemp -d "${TMPDIR:-/tmp}/pyadamas-sh-check.XXXXXX") || fallback "mktemp 失败" 2
  "$SELFHOST_BIN" check "$SRC_ABS" > "$TMP/chk.out" 2> "$TMP/chk.err"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    cat "$TMP/chk.out"
    exit 0
  fi
  if [ "$rc" -eq 1 ]; then
    fallback "自举 check 拒绝（$(first_err "$TMP/chk.err")）" 1
  fi
  fallback "自举 check 崩溃 rc=$rc（$(first_err "$TMP/chk.err")）" "$rc"
fi

command -v as >/dev/null 2>&1 || fallback "缺少 as（自举产物需要 GNU as）" 2
command -v cc >/dev/null 2>&1 || fallback "缺少 cc（自举产物需要链接器驱动）" 2
if [ -z "$RT_O" ] || [ ! -f "$RT_O" ]; then fallback "找不到 rt.o（PYADAMAS_RT_O / 自举二进制同目录）" 2; fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/pyadamas-sh.XXXXXX") || fallback "mktemp 失败" 2

# 多模块：链接的每一份汇编都要与同一次参考构建逐字节一致。
# 只使用独立空缓存：不能把上一次构建的 .o 或 .s 当成本次的证据。
checked_modules() {
  local ref="$TMP/reference" seed="$TMP/modules" asm obj dir name
  local -a reference candidates matches other
  mkdir -p "$ref" "$seed" || fallback "模块等价检查失败：无法创建工作目录" 2
  # 保留种子实际构建闭包的入口：依赖可能要求启用 unknown 索引或统一标签 ABI。
  if ! env $CONTRACT_ENV PYADAMAS_MODCACHE="$seed" "$SELFHOST_BIN" check --emit-entry "-O$OPTLEVEL" "$SRC_ABS" \
      > "$TMP/closure.s" 2> "$TMP/modules.err"; then
    fallback "自举依赖编译失败：$(first_err "$TMP/modules.err")" 2
  fi
  # stage0 asm 只发入口。build -c 在同一张依赖图中生成入口和每个依赖的 mod.s。
  if ! env -i PATH="$PATH" $CONTRACT_ENV "${STDLIB_ENV[@]}" PYADAMAS_CACHE_DIR="$ref" \
      "$STAGE0_BIN" build -c --rebuild "-O$OPTLEVEL" -o "$TMP/ref.o" "$SRC_ABS" \
      > "$TMP/chain.out" 2> "$TMP/chain.err"; then
    fallback "模块等价检查失败：参考构建失败：$(first_err "$TMP/chain.err")" 2
  fi
  shopt -s nullglob
  reference=("$ref"/*/mod.s)
  candidates=("$seed"/*/mod.s)
  matches=("$ref"/_1_1entry_1_1-v0-*/mod.s)
  if (( ${#candidates[@]} == 0 || ${#reference[@]} != ${#candidates[@]} + 1 || ${#matches[@]} != 1 )); then
    fallback "模块等价检查失败：依赖集合不一致" 2
  fi
  # 原单文件闸已通过。链接对象还须与完整参考构建逐字节相同。
  # 单文件入口不适用时只接受本次种子生成的完整入口，绝不拼改汇编。
  if ! cmp -s "$TMP/prog.s" "${matches[0]}"; then
    if [ ! -s "$TMP/closure.s" ] || ! cmp -s "$TMP/closure.s" "${matches[0]}"; then
      fallback "模块等价检查失败：入口与完整构建不一致" 2
    fi
    ENTRY_ASM="$TMP/closure.s"
  fi
  # 两端缓存键只共享编码模块名；检查一一对应，不按 glob 顺序配对。
  for asm in "${candidates[@]}"; do
    dir=${asm%/mod.s}; name=${dir##*/}; name=${name%-*}
    matches=("$ref/$name"-v0-*/mod.s)
    other=("$seed/$name"-*/mod.s)
    if [[ -z "$name" || "$name" == _1_1entry_1_1 || ! -s "$asm" ]] ||
       (( ${#matches[@]} != 1 || ${#other[@]} != 1 )); then
      fallback "模块等价检查失败：无法唯一匹配 $name" 2
    fi
    cmp -s "$asm" "${matches[0]}" || fallback "模块等价检查失败：$name 汇编不一致" 2
    # 仅重新汇编已验证的自举输出；绝不链接参考对象或缓存对象。
    obj="$TMP/dep-${#MODULE_OBJS[@]}.o"
    as --64 -o "$obj" "$asm" 2> "$TMP/as.err" || fallback "自举产物汇编失败（$name：$(first_err "$TMP/as.err")）" 2
    MODULE_OBJS+=("$obj")
  done
  shopt -u nullglob
}

# R75：**种子编译器也必须跑在契约 env 下**（与下面的 stage0 参考一致）。
# 否则种子按生产默认发射、参考按契约 env 发射，等价闸对所有程序都会失败，
# 自举路径退化成 100% 回退（R74 实测 -O2 接管率仅 2% 的根因）。
CONTRACT_ENV="PYADAMAS_NO_RA=1 PYADAMAS_FWD_TEMP=0 PYADAMAS_SLOT_FWD=0 PYADAMAS_FWD_GLOBAL=0"
CONTRACT_ENV="$CONTRACT_ENV PYADAMAS_CALL_LEA=0 PYADAMAS_INT_TESTFUSE=0 PYADAMAS_STG_FWD=0"
CONTRACT_ENV="$CONTRACT_ENV PYADAMAS_LEN_CMP=0 PYADAMAS_IDX_FAST=0 PYADAMAS_RA_SLOTALIAS=0"
CONTRACT_ENV="$CONTRACT_ENV PYADAMAS_EXIT_DEC_ELIDE=0 PYADAMAS_STR_INT_INLINE=1 PYADAMAS_I2S_RANGE=0"
CONTRACT_ENV="$CONTRACT_ENV CANON_IR_TEXT=1"
# 和完整构建共用安装包的标准库；调用方未指定时两边保留默认发现机制。
STDLIB_ENV=()
if [ -n "${PYADAMAS_STDLIB:-}" ]; then STDLIB_ENV=("PYADAMAS_STDLIB=$PYADAMAS_STDLIB"); fi
# R85：默认只构建一次，不在用户进程中做双跑。失败可回退，但绝不重跑已启动的程序。
strict_asm=${PYADAMAS_SELFHOST_STRICT:-0}
if ! stage0_available || [ "$strict_asm" != 1 ]; then
  if [ "$MODE" = asm ]; then
    env $CONTRACT_ENV "$SELFHOST_BIN" asm "-O$OPTLEVEL" "$SRC_ABS" 2> "$TMP/seed.err"
  else
    env $CONTRACT_ENV PYADAMAS_RT_O="$RT_O" "$SELFHOST_BIN" build "-O$OPTLEVEL" \
      -o "$TMP/prog.bin" "$SRC_ABS" > "$TMP/seed.out" 2> "$TMP/seed.err"
  fi
  rc=$?
  if [ "$MODE" = asm ] && [ "$rc" -eq 0 ]; then exit 0; fi
  if [ "$rc" -ne 0 ]; then
    if stage0_available; then
      fallback "自举编译器拒绝/不支持 rc=$rc（$(first_err "$TMP/seed.err")）" "$rc"
    fi
    # 保留 seed 原始诊断，区分入口拒绝、依赖拒绝、汇编和链接错误。
    cat "$TMP/seed.err" >&2
    exit "$rc"
  fi
else
  # asm CLI 与 build/check 共用安装包标准库解析；旧 canonical 入口依赖当前目录。
  env $CONTRACT_ENV "$SELFHOST_BIN" asm "-O$OPTLEVEL" "$SRC_ABS" > "$TMP/prog.s" 2> "$TMP/seed.err"
  SH_RC=$?
  if [ "$SH_RC" -ne 0 ]; then
    fallback "自举编译器拒绝/不支持 rc=$SH_RC（$(first_err "$TMP/seed.err")）" 2
  fi
  [ -s "$TMP/prog.s" ] || fallback "自举编译器产出为空 asm" 2

  # ---- 等价性闸（默认开）：自举 asm 必须与 stage0 同档「契约 env」逐字节一致 ----
  # pa（自举编译器）只保证在 canonical 契约 env 下与 stage0 同档 asm 逐字节一致
  #（-O0 见 tools/selfhost_asm_diff.sh，-O2 见 tools/selfhost_o2_asm_match.py 的 M2/M4 口径）。
  # 这里在交付产物前做一次 stage0 `asm` 对拍：一致才交付自举产物，不一致回退 ——
  # 避免「pa 接受了但建模不完整」的静默错值。TYPE_TAGS 故意不钉死：stage0 在生产里
  # 对含 isinstance 的程序按需开标签，pa 未建模标签路径 → 这类程序会因 asm 不一致回退。
  # 关闭闸门（只看自举接受/拒绝）：PYADAMAS_SELFHOST_UNGATED=1。
  if env -i PATH="$PATH" $CONTRACT_ENV "${STDLIB_ENV[@]}" "$STAGE0_BIN" asm "-O$OPTLEVEL" "$SRC_ABS" > "$TMP/ref.s" 2> "$TMP/ref.err"; then
    if ! cmp -s "$TMP/prog.s" "$TMP/ref.s"; then
      fallback "自举 asm 与 stage0 -O$OPTLEVEL（契约 env）不一致：pa 未逐字节复刻该程序，为避免静默错值回退（PYADAMAS_SELFHOST_UNGATED=1 可关闭闸门）" 2
    fi
  else
    fallback "stage0 契约参考 asm 发射失败（$(first_err "$TMP/ref.err")）" 2
  fi

  if [ "$MODE" = "asm" ]; then
    cat "$TMP/prog.s"
    exit 0
  fi

  ENTRY_ASM="$TMP/prog.s"
  MODULE_OBJS=()
  if LC_ALL=C grep -Eq '^[[:space:]]*leaq pyadamas[$][[:alnum:]_]+[$]v[$]0[$]ready[(]%rip[)]' "$TMP/prog.s"; then
    checked_modules
  fi
  if ! as --64 -o "$TMP/prog.o" "$ENTRY_ASM" 2> "$TMP/as.err"; then
    fallback "自举产物汇编失败（$(first_err "$TMP/as.err")）" 2
  fi
  if ! cc -O0 -o "$TMP/prog.bin" "$TMP/prog.o" "${MODULE_OBJS[@]}" "$RT_O" -lm -lpthread -ldl 2> "$TMP/cc.err"; then
    fallback "自举产物链接失败（$(first_err "$TMP/cc.err")）" 2
  fi
fi

# 输出路径与 stage0 同义：build 默认 <src 去 .py>；run 默认临时文件（跑完删）。
if [ -z "$OUT" ]; then
  if [ "$MODE" = "run" ]; then
    OUT="$TMP/prog.bin"
  else
    OUT=$SRC
    case "$OUT" in *.py) OUT=${OUT%%.py} ;; esac
  fi
fi
if [ "$OUT" != "$TMP/prog.bin" ]; then
  cp -f "$TMP/prog.bin" "$OUT" || fallback "无法写出产物：$OUT" 2
  chmod +x "$OUT" 2>/dev/null || true
fi

if [ "$MODE" = "run" ]; then
  "$OUT" "${PROG_ARGS[@]}"
  exit $?
fi
exit 0
