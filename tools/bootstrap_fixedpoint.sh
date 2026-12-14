#!/usr/bin/env bash
# tools/bootstrap_fixedpoint.sh —— 自举 fixed-point（bootstrap）雏形：stage0 -> stage1 -> stage2 探针
#
# 口径（docs/self-hosting.md §6、docs/arch/75-r31-fixedpoint.md）：
#   stage0 = C++ 编译器（唯一构建者）
#   stage1 = stage0(pa 写的编译器源码)   —— 本脚本产出的 pa_stage0 二进制
#   stage2 = stage1(pa 写的编译器源码)   —— 当前不可达；本脚本把「差什么」变成实测证据
#   stage2 验收 = 两代产物逐字节一致（asm 确定性成立时比 asm/二进制，否则归一化 asm + 行为等价）
#
# 四个阶段（每步都落机器可读结果）：
#   [1/4] s1_build      amalgamation -> stage0 build -> pa_stage0（+ 同输入重建确定性）
#   [2/4] s1_functional pa_stage0 编译 pa 用例 -> .s -> cc -O0 + rt.o -> 运行；stdout/退出码
#                       与 CPython、以及 stage0 编译产物分别对比；.s 两次发射确定性
#   [3/4] s1_canonical  pa_stage0 --mode=canonical 的 IR/asm 与 stage0 ir/asm -O0 逐字节对比
#                       （fixed-point 的产物确定性前置；tests/compiler/asm_cases 的 int 用例）
#   [4/4] s2_selfapply  stage1 编译自身（native/canonical/auto）+ selfhost 逐模块探针 + 缺口普查
#
# 产物：
#   <work>/pa_compiler_src.py    拼接源码（parser+asm+lower+pa_compiler；parser/asm 去尾部 main）
#   <work>/pa_stage0             stage1 编译器二进制（唯一构建者仍是 stage0）
#   <work>/results/*.tsv         逐项结果（用例 / canonical / 探针 / 元信息）
#   <work>/results/census.json   缺口普查（超出 native 子集的 AST 构造 / 注解 / 运行期 API）
#   <json>                       汇总 JSON（每步耗时 / 产物 sha256 / diff 状态 / verdict）
#
# 用法：bash tools/bootstrap_fixedpoint.sh [选项]
#   --stage0 PATH     stage0 编译器（默认 <repo>/build/lead/pyadamas；worktree 下回退主仓库同路径）
#   --rt-o PATH       stage0 runtime 目标文件（默认 stage0 同目录 rt.o）
#   --o-level LVL     stage1 编译器构建档位（默认 -O2）
#   --max-cases N     功能对拍用例上限（默认全部；末尾 4 个是 tests/run 真实语料）
#   --quick           快速模式 = --max-cases 5
#   --no-canonical    跳过 canonical IR/asm 逐字节对比
#   --work DIR        工作目录（默认 mktemp -d；目录须不存在或为空）
#   --keep            保留工作目录（默认运行结束只留 JSON）
#   --json PATH       汇总 JSON（默认 ${TMPDIR:-/tmp}/bootstrap_fixedpoint.json）
#   -h|--help         帮助
#
# 退出码：0 = stage1 验证通过且 stage2 探针状态自洽（当前期望：fail-closed rc=2、无产物）；
#         1 = 有失败或静默产物；2 = 环境/参数错误。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
TAB=$(printf '\t')

STAGE0=${BOOTSTRAP_STAGE0:-}
RT_O=${BOOTSTRAP_RT_O:-}
OLEVEL=-O2
MAX_CASES=0
NO_CANONICAL=0
WORK=
WORK_GIVEN=0
KEEP=0
JSON_PATH=
FAILS=0

die() { echo "bootstrap_fixedpoint: $*" >&2; exit 2; }
failrun() { echo "bootstrap_fixedpoint: $*" >&2; exit 1; }
say() { echo "$*"; }
now_ns() { date +%s%N; }
sha_of() { sha256sum "$1" | cut -d' ' -f1; }
first_line() { head -1 "$1" 2>/dev/null; }

usage() {
  echo "用法：bash tools/bootstrap_fixedpoint.sh [--stage0 PATH] [--rt-o PATH]"
  echo "        [--o-level -O0|-O1|-O2|-O3] [--max-cases N] [--quick] [--no-canonical]"
  echo "        [--work DIR] [--keep] [--json PATH]"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --stage0) [ $# -ge 2 ] || die "missing value for --stage0"; STAGE0=$2; shift 2 ;;
    --rt-o) [ $# -ge 2 ] || die "missing value for --rt-o"; RT_O=$2; shift 2 ;;
    --o-level) [ $# -ge 2 ] || die "missing value for --o-level"; OLEVEL=$2; shift 2 ;;
    --max-cases) [ $# -ge 2 ] || die "missing value for --max-cases"; MAX_CASES=$2; shift 2 ;;
    --quick) MAX_CASES=5; shift ;;
    --no-canonical) NO_CANONICAL=1; shift ;;
    --work) [ $# -ge 2 ] || die "missing value for --work"; WORK=$2; WORK_GIVEN=1; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --json) [ $# -ge 2 ] || die "missing value for --json"; JSON_PATH=$2; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

case "$MAX_CASES" in
  ''|*[!0-9]*) die "--max-cases must be a non-negative integer: $MAX_CASES" ;;
esac

# ---------- 前置检查 ----------
for tool in cc python3 sha256sum diff cmp wc cut head grep; do
  command -v "$tool" > /dev/null 2>&1 || die "missing required tool: $tool"
done

if [ -z "$STAGE0" ]; then
  GIT_COMMON=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  for cand in "$ROOT/build/lead/pyadamas"; do
    if [ -x "$cand" ]; then STAGE0=$cand; break; fi
  done
  if [ -z "$STAGE0" ] && [ -n "$GIT_COMMON" ]; then
    main_root=$(cd "$GIT_COMMON/.." && pwd)
    cand=$main_root/build/lead/pyadamas
    if [ -x "$cand" ]; then STAGE0=$cand; fi
  fi
  [ -n "$STAGE0" ] || STAGE0=$ROOT/build/lead/pyadamas
fi
[ -x "$STAGE0" ] || die "stage0 not executable: $STAGE0（stage0 是 C++ 构建产物，本脚本不构建它）"
if [ -z "$RT_O" ]; then RT_O=$(dirname "$STAGE0")/rt.o; fi
[ -f "$RT_O" ] || die "stage0 runtime object not found: $RT_O（用 --rt-o 指定）"

# ---------- 工作目录 ----------
if [ "$WORK_GIVEN" = "0" ]; then
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/bootstrap-fp.XXXXXX") || die "mktemp failed"
  if [ "$KEEP" = "0" ]; then trap 'rm -rf "$WORK"' EXIT; fi
else
  if [ -e "$WORK" ]; then
    [ -d "$WORK" ] || die "work path is not a directory: $WORK"
    [ -z "$(ls -A "$WORK")" ] || die "work dir is not empty: $WORK"
  else
    mkdir -p "$WORK" || die "cannot create work dir: $WORK"
  fi
fi
if [ -z "$JSON_PATH" ]; then JSON_PATH=${TMPDIR:-/tmp}/bootstrap_fixedpoint.json; fi
RES=$WORK/results
mkdir -p "$RES" || die "cannot create results dir: $RES"

# stage0 缓存隔离：每轮用 work 目录内的独立缓存，保证耗时可复现（不随其它构建的缓存状态漂移）。
STAGE0_CACHE=$WORK/.stage0-cache
mkdir -p "$STAGE0_CACHE" || die "cannot create stage0 cache dir: $STAGE0_CACHE"
export PYADAMAS_CACHE_DIR=$STAGE0_CACHE

meta() { echo "$1$TAB$2" >> "$RES/meta.tsv"; }

STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
meta started_at "$STARTED_AT"
meta tool "tools/bootstrap_fixedpoint.sh"
meta docs "docs/arch/75-r31-fixedpoint.md"
meta stage0_path "$STAGE0"
meta stage0_sha256 "$(sha_of "$STAGE0")"
meta stage0_version "$("$STAGE0" --help 2>&1 | head -1)"
meta rt_o_path "$RT_O"
meta rt_o_sha256 "$(sha_of "$RT_O")"
meta o_level "$OLEVEL"
meta host_arch "$(uname -srm)"
meta nproc "$(nproc 2>/dev/null || echo unknown)"
meta git_head "$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
meta git_dirty_files "$(git -C "$ROOT" status --porcelain 2>/dev/null | wc -l)"
meta work_dir "$WORK"
meta json_path "$JSON_PATH"
meta stage0_cache_dir "$STAGE0_CACHE"

# 拼接（R39 拆分后显式文件列表）：parser.py / asm.py 去掉尾部入口（`def main() -> int:` 起）后与
# asm_parse/asm_analysis/asm_emit.py、lower_base/lower_expr/lower_stmt.py、pa_compiler.py 合并。
cut_tail_main() {
  local ln
  ln=$(grep -n '^def main() -> int:$' "$1" | head -1 | cut -d: -f1)
  if [ -n "$ln" ]; then
    head -n $((ln - 1)) "$1"
  else
    cat "$1"
  fi
}

say "bootstrap fixed-point (stage0 -> stage1 -> stage2 probe)"
say "  stage0 : $STAGE0"
say "  rt.o   : $RT_O"
say "  work   : $WORK"
say ""

# ========================================================================
# [1/4] s1_build：amalgamation + stage0 build + 重建确定性
# ========================================================================
say "[1/4] s1_build: amalgamate per tools/selfhost_manifest.py --emit compiler（parser+asm+lower+pc）"
STAGE_T0=$(now_ns)
AMALG=$WORK/pa_compiler_src.py
python3 "$ROOT/tools/selfhost_manifest.py" --emit compiler --abi-dir "$WORK" > "$AMALG" || failrun "amalgamation failed"
STAGE_T1=$(now_ns)
AMALG_MS=$(( (STAGE_T1 - STAGE_T0) / 1000000 ))
AMALG_LINES=$(wc -l < "$AMALG")
AMALG_BYTES=$(wc -c < "$AMALG")
AMALG_SHA=$(sha_of "$AMALG")
say "      amalgamated: $AMALG_LINES lines / $AMALG_BYTES bytes sha256=${AMALG_SHA:0:16}... (${AMALG_MS}ms)"

BIN=$WORK/pa_stage0
B0=$(now_ns)
"$STAGE0" build "$OLEVEL" -o "$BIN" "$AMALG" 2> "$WORK/s1_build.err" || {
  head -20 "$WORK/s1_build.err" >&2
  failrun "stage0 build of amalgamated compiler failed"
}
B1=$(now_ns)
BUILD_MS=$(( (B1 - B0) / 1000000 ))
BIN_BYTES=$(wc -c < "$BIN")
BIN_SHA=$(sha_of "$BIN")
# 重建确定性：清空 stage0 缓存后对同一输入再冷构建一次（fixed-point 要求 stage0 输出确定）。
# 注：stage0 会把入口源码路径内嵌进二进制，所以「同路径重建」才逐字节；不同 work 目录的
# 二进制 sha 本来就不同（记录 amalgamated_sha256 作为路径无关的输入指纹）。
rm -rf "$STAGE0_CACHE" && mkdir -p "$STAGE0_CACHE" || failrun "cannot reset stage0 cache"
B2=$(now_ns)
"$STAGE0" build "$OLEVEL" -o "$BIN" "$AMALG" 2> "$WORK/s1_rebuild.err" || failrun "stage0 rebuild failed"
B3=$(now_ns)
REBUILD_MS=$(( (B3 - B2) / 1000000 ))
REBUILD_SHA=$(sha_of "$BIN")
BUILD_DET=0
if [ "$BIN_SHA" = "$REBUILD_SHA" ]; then BUILD_DET=1; fi
CLI_RC=0
"$BIN" > /dev/null 2>&1 || CLI_RC=$?
if [ "$CLI_RC" != "2" ]; then
  say "      WARN: pa_stage0 without args exits $CLI_RC (expected 2 = usage/fail-closed)"
fi
say "      stage0 build $OLEVEL (cold cache): ${BUILD_MS}ms; binary ${BIN_BYTES}B sha256=${BIN_SHA:0:16}..."
say "      rebuild (cold cache, same path): ${REBUILD_MS}ms deterministic=$BUILD_DET"
printf '%s\n' "amalgamate_ms$TAB$AMALG_MS" "amalgamated_lines$TAB$AMALG_LINES" "amalgamated_bytes$TAB$AMALG_BYTES" "amalgamated_sha256$TAB$AMALG_SHA" "build_ms$TAB$BUILD_MS" "rebuild_ms$TAB$REBUILD_MS" "binary_bytes$TAB$BIN_BYTES" "binary_sha256$TAB$BIN_SHA" "rebuild_sha256$TAB$REBUILD_SHA" "deterministic$TAB$BUILD_DET" "cli_usage_rc$TAB$CLI_RC" "build_ok$TAB"1 "stage1_binary$TAB$BIN" >> "$RES/s1_build.tsv"
meta stage_s1_build_ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
say ""
# ========================================================================
# [2/4] s1_functional：stage1 编译用例 -> .s -> cc+rt.o -> 运行；与 CPython / stage0 产物对比
# ========================================================================
say "[2/4] s1_functional: stage1 -> .s -> cc -O0 + rt.o -> run; diff vs CPython & stage0"
STAGE_T0=$(now_ns)
CASES=()
shopt -s nullglob
for f in "$ROOT"/tests/compiler/e2e_cases/*.py; do CASES+=("$f"); done
# 末尾追加 R30 真语料扫描中 accepted 的 tests/run 文件（README §4：4 个，输出与 CPython 逐字节）
for f in "$ROOT"/tests/run/455_divconst_pow2.py "$ROOT"/tests/run/514_masked_outer.py "$ROOT"/tests/run/52_range_bounds.py "$ROOT"/tests/run/contract_typed_ok.py; do
  if [ -f "$f" ]; then CASES+=("$f"); fi
done
if [ "$MAX_CASES" != "0" ] && [ "${#CASES[@]}" -gt "$MAX_CASES" ]; then
  CASES=("${CASES[@]:0:$MAX_CASES}")
fi
if [ "${#CASES[@]}" -lt 5 ]; then
  failrun "need at least 5 functional cases, got ${#CASES[@]}"
fi
n_e2e=0
for c in "${CASES[@]}"; do
  case "$c" in */e2e_cases/*) n_e2e=$((n_e2e + 1)) ;; esac
done
say "      corpus: ${#CASES[@]} cases (e2e=$n_e2e, tests_run=$(( ${#CASES[@]} - n_e2e )))"

echo "name${TAB}corpus${TAB}ok${TAB}compile_us${TAB}compile_ms${TAB}asm_lines${TAB}asm_sha256${TAB}deterministic${TAB}cc_ms${TAB}run_ms${TAB}out_cpython${TAB}out_stage0${TAB}err" > "$RES/s1_cases.tsv"
f_pass=0; f_fail=0; f_det=0; f_cp=0; f_s0=0
f_us=0; f_cc=0; f_run=0; f_asm_lines=0
for src0 in "${CASES[@]}"; do
  name=$(basename "$src0" .py)
  src=$(cd "$(dirname "$src0")" && pwd)/$(basename "$src0")
  corpus=e2e
  case "$src" in
    */e2e_cases/*) corpus=e2e ;;
    *) corpus=tests_run ;;
  esac
  rm -f "$WORK/case.s" "$WORK/case.s2" "$WORK/case.bin" "$WORK/case.ref"
  rm -f "$WORK/act.txt" "$WORK/act.err" "$WORK/exp.txt" "$WORK/exp.err" "$WORK/ref.txt"
  rm -f "$WORK/case.stats" "$WORK/cc.err" "$WORK/ref.err"
  t0=$(now_ns)
  "$BIN" "$src" "$WORK/case.s" --stats 2> "$WORK/case.stats"
  crc=$?
  t1=$(now_ns)
  if [ "$crc" != "0" ]; then
    err=$(first_line "$WORK/case.stats" | cut -c1-160)
    say "  FAIL $name (stage1 rc=$crc: $err)"
    echo "$name$TAB$corpus$TAB0$TAB0$TAB0$TAB0$TAB-$TAB0$TAB0$TAB0$TAB0$TAB0$TAB$err" >> "$RES/s1_cases.tsv"
    f_fail=$((f_fail + 1)); FAILS=$((FAILS + 1))
    continue
  fi
  cms=$(( (t1 - t0) / 1000000 ))
  us=$(grep -o 'total_us=[0-9]*' "$WORK/case.stats" | cut -d= -f2 | head -1)
  [ -n "$us" ] || us=0
  asm_sha=$(sha_of "$WORK/case.s")
  asm_lines=$(wc -l < "$WORK/case.s")
  det=0
  "$BIN" "$src" "$WORK/case.s2" 2> /dev/null
  if cmp -s "$WORK/case.s" "$WORK/case.s2"; then det=1; fi
  # cc -O0 汇编链接（native 后端自包含 .s + stage0 runtime）
  t2=$(now_ns)
  if ! cc -O0 -o "$WORK/case.bin" "$WORK/case.s" "$RT_O" -lm -lpthread -ldl 2> "$WORK/cc.err"; then
    err=$(first_line "$WORK/cc.err" | cut -c1-160)
    say "  FAIL $name (cc: $err)"
    echo "$name$TAB$corpus$TAB0$TAB$us$TAB$cms$TAB$asm_lines$TAB$asm_sha$TAB$det$TAB0$TAB0$TAB0$TAB0$TAB$err" >> "$RES/s1_cases.tsv"
    f_fail=$((f_fail + 1)); FAILS=$((FAILS + 1))
    continue
  fi
  t3=$(now_ns)
  cc_ms=$(( (t3 - t2) / 1000000 ))
  ( cd "$WORK" && "$WORK/case.bin" > "$WORK/act.txt" 2> "$WORK/act.err" )
  arc=$?
  t4=$(now_ns)
  run_ms=$(( (t4 - t3) / 1000000 ))
  python3 "$src" > "$WORK/exp.txt" 2> "$WORK/exp.err"
  erc=$?
  out_cp=0
  if cmp -s "$WORK/act.txt" "$WORK/exp.txt" && [ "$arc" = "$erc" ]; then out_cp=1; fi
  # stage0 交叉校验：同一份 pa 源码由 stage0 build -O0 编译，行为必须一致（证明用例是合法 pa）
  out_s0=0
  s0_note=
  if "$STAGE0" build -O0 -o "$WORK/case.ref" "$src" 2> "$WORK/ref.err"; then
    ( cd "$WORK" && "$WORK/case.ref" > "$WORK/ref.txt" 2> /dev/null )
    rrc=$?
    if cmp -s "$WORK/act.txt" "$WORK/ref.txt" && [ "$arc" = "$rrc" ]; then out_s0=1; fi
  else
    s0_note=$(first_line "$WORK/ref.err" | cut -c1-120)
  fi
  ok=0
  if [ "$out_cp" = "1" ] && [ "$out_s0" = "1" ] && [ "$det" = "1" ]; then ok=1; fi
  err=
  if [ "$ok" = "0" ]; then
    [ "$out_cp" = "0" ] && err="stdout/rc != CPython"
    [ "$out_s0" = "0" ] && err="$err; != stage0${s0_note:+ (stage0: $s0_note)}"
    [ "$det" = "0" ] && err="$err; .s not deterministic"
    err=$(echo "$err" | cut -c1-200)
    say "  FAIL $name ($err)"
    f_fail=$((f_fail + 1)); FAILS=$((FAILS + 1))
  else
    say "  OK   $name [${corpus}] compile=${us}us asm=${asm_lines}L sha256=${asm_sha:0:12} cc=${cc_ms}ms run=${run_ms}ms"
    f_pass=$((f_pass + 1))
  fi
  f_det=$((f_det + det))
  f_cp=$((f_cp + out_cp))
  f_s0=$((f_s0 + out_s0))
  f_us=$((f_us + us))
  f_cc=$((f_cc + cc_ms))
  f_run=$((f_run + run_ms))
  f_asm_lines=$((f_asm_lines + asm_lines))
  echo "$name$TAB$corpus$TAB$ok$TAB$us$TAB$cms$TAB$asm_lines$TAB$asm_sha$TAB$det$TAB$cc_ms$TAB$run_ms$TAB$out_cp$TAB$out_s0$TAB$err" >> "$RES/s1_cases.tsv"
done

N_CASES=$((f_pass + f_fail))
if [ "$f_pass" -gt 0 ]; then
  avg_us=$((f_us / f_pass)); avg_cc=$((f_cc / f_pass)); avg_run=$((f_run / f_pass))
else
  avg_us=0; avg_cc=0; avg_run=0
fi
say "      stage1 functional: pass=$f_pass fail=$f_fail | cpython_ok=$f_cp stage0_ok=$f_s0 det_ok=$f_det"
say "      avg: compile=${avg_us}us cc=${avg_cc}ms run=${avg_run}ms | total asm lines=$f_asm_lines"
if [ "$f_fail" != "0" ] || [ "$f_pass" -lt 5 ]; then
  say "      RESULT: functional gate FAILED (fail=$f_fail pass=$f_pass < 5?)"
else
  say "      RESULT: functional gate OK ($f_pass/$N_CASES)"
fi
meta functional_cases "$N_CASES"
meta functional_pass "$f_pass"
meta functional_fail "$f_fail"
meta functional_cpython_ok "$f_cp"
meta functional_stage0_ok "$f_s0"
meta functional_deterministic "$f_det"
meta functional_asm_lines "$f_asm_lines"
meta functional_avg_compile_us "$avg_us"
meta functional_avg_cc_ms "$avg_cc"
meta functional_avg_run_ms "$avg_run"
meta stage_s1_functional_ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
say ""
# ========================================================================
# [3/4] s1_canonical：pa_stage0 --mode=canonical 与 stage0 ir/asm -O0 逐字节对比
#   canonical 全链 = AST -> lower（忠实 stage0 IR 文本）-> asm 发射器（R39 拆分文件，见 [1] 拼接列表）
#   fixed-point 的产物确定性前置：同一 int 子集上，自举编译器产出的 IR/asm 与 stage0 完全一致。
#   注：canonical 建模的是 stage0 的「简化 -O0 路径」，故 ref 侧固定下列开关（与 tools/selfhost_asm_diff.sh 同口径）。
# ========================================================================
say "[3/4] s1_canonical: pa_stage0 --mode=canonical IR/asm vs stage0 -O0 (byte-identical)"
STAGE_T0=$(now_ns)
CANON_DIR=$ROOT/tests/compiler/asm_cases
CANON_SKIP=0
CANON_SKIP_REASON=
echo "name${TAB}ir_equal${TAB}asm_equal${TAB}asm_lines${TAB}asm_sha256${TAB}ir_diff_lines${TAB}asm_diff_lines${TAB}first_diff${TAB}emit_ms${TAB}err" > "$RES/s1_canonical.tsv"
if [ "$NO_CANONICAL" = "1" ]; then
  CANON_SKIP=1; CANON_SKIP_REASON="requested (--no-canonical)"
elif [ ! -d "$CANON_DIR" ]; then
  CANON_SKIP=1; CANON_SKIP_REASON="case dir missing: $CANON_DIR"
else
  CANON_PROBE=$(ls "$CANON_DIR"/*.py 2>/dev/null | head -1)
  if [ -z "${CANON_PROBE:-}" ]; then
    CANON_SKIP=1; CANON_SKIP_REASON="no cases in $CANON_DIR"
  elif ! "$STAGE0" ir -O0 "$CANON_PROBE" 2>/dev/null | grep -q '  ; @'; then
    CANON_SKIP=1; CANON_SKIP_REASON="stage0 IR dump lacks line annotations (needs R29+ stage0)"
  fi
fi
if [ "$CANON_SKIP" = "1" ]; then
  say "      SKIP canonical: $CANON_SKIP_REASON"
  meta canonical_skipped 1
  meta canonical_skip_reason "$CANON_SKIP_REASON"
else
  meta canonical_skipped 0
  # 固定简化开关（只影响 stage0 ref 的 -O0 形态；pa_stage0 canonical 内部等价）
  export PYADAMAS_NO_RA=1 PYADAMAS_FWD_TEMP=0 PYADAMAS_SLOT_FWD=0 PYADAMAS_FWD_GLOBAL=0
  export PYADAMAS_CALL_LEA=0 PYADAMAS_INT_TESTFUSE=0 PYADAMAS_STG_FWD=0 PYADAMAS_LEN_CMP=0
  export PYADAMAS_IDX_FAST=0 PYADAMAS_RA_SLOTALIAS=0
  # R33：EXIT_DEC_ELIDE 默认翻回开后 -O0 IR 全局释放变 pa_rc_dec_exit（lower.py 只发 rc_dec），
  # 与 selfhost_asm_diff.sh 同口径固定关掉。
  export PYADAMAS_EXIT_DEC_ELIDE=0
  export PYADAMAS_STR_INT_INLINE=1 PYADAMAS_I2S_RANGE=0
  # R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；本步 canonical 判据要读 <out>.ir。
  export CANON_IR_TEXT=1
  c_ir_ok=0; c_asm_ok=0; c_fail=0; c_lines=0
  for f in "$CANON_DIR"/*.py; do
    name=$(basename "$f" .py)
    rm -f "$WORK/can.mine" "$WORK/can.mine.ir" "$WORK/can.ref.ir" "$WORK/can.ref.s" "$WORK/can.err"
    t0=$(now_ns)
    "$BIN" "$f" "$WORK/can.mine" --mode=canonical 2> "$WORK/can.err"
    crc=$?
    t1=$(now_ns)
    emit_ms=$(( (t1 - t0) / 1000000 ))
    if [ "$crc" != "0" ] || [ ! -s "$WORK/can.mine" ]; then
      err=$(first_line "$WORK/can.err" | cut -c1-160)
      say "  FAIL $name (canonical rc=$crc: $err)"
      echo "$name$TAB0$TAB0$TAB0$TAB-$TAB0$TAB0$TAB$TAB$emit_ms$TAB$err" >> "$RES/s1_canonical.tsv"
      c_fail=$((c_fail + 1)); FAILS=$((FAILS + 1))
      continue
    fi
    if ! "$STAGE0" ir -O0 "$f" > "$WORK/can.ref.ir" 2> "$WORK/can.ir.err"; then
      err=$(first_line "$WORK/can.ir.err" | cut -c1-160)
      say "  FAIL $name (stage0 ir: $err)"
      echo "$name$TAB0$TAB0$TAB0$TAB-$TAB0$TAB0$TAB$TAB$emit_ms$TAB$err" >> "$RES/s1_canonical.tsv"
      c_fail=$((c_fail + 1)); FAILS=$((FAILS + 1))
      continue
    fi
    if ! "$STAGE0" asm -O0 "$f" > "$WORK/can.ref.s" 2> "$WORK/can.asm.err"; then
      err=$(first_line "$WORK/can.asm.err" | cut -c1-160)
      say "  FAIL $name (stage0 asm: $err)"
      echo "$name$TAB0$TAB0$TAB0$TAB-$TAB0$TAB0$TAB$TAB$emit_ms$TAB$err" >> "$RES/s1_canonical.tsv"
      c_fail=$((c_fail + 1)); FAILS=$((FAILS + 1))
      continue
    fi
    ir_eq=0; asm_eq=0; ir_diff=0; asm_diff=0; first=
    if cmp -s "$WORK/can.mine.ir" "$WORK/can.ref.ir"; then
      ir_eq=1
    else
      ir_diff=$(diff "$WORK/can.ref.ir" "$WORK/can.mine.ir" | grep -c '^[<>]')
      first=$(diff "$WORK/can.ref.ir" "$WORK/can.mine.ir" | grep -m1 '^[<>]' | cut -c1-120)
    fi
    if cmp -s "$WORK/can.mine" "$WORK/can.ref.s"; then
      asm_eq=1
    else
      asm_diff=$(diff "$WORK/can.ref.s" "$WORK/can.mine" | grep -c '^[<>]')
      [ -n "$first" ] || first=$(diff "$WORK/can.ref.s" "$WORK/can.mine" | grep -m1 '^[<>]' | cut -c1-120)
    fi
    asm_sha=$(sha_of "$WORK/can.mine")
    asm_lines=$(wc -l < "$WORK/can.mine")
    c_lines=$((c_lines + asm_lines))
    err=
    if [ "$ir_eq" = "1" ] && [ "$asm_eq" = "1" ]; then
      c_ir_ok=$((c_ir_ok + 1)); c_asm_ok=$((c_asm_ok + 1))
      say "  OK   $name ($asm_lines asm lines, IR+asm byte-identical, sha256=${asm_sha:0:12})"
    else
      [ "$ir_eq" = "0" ] && err="IR differs ($ir_diff lines)"
      [ "$asm_eq" = "0" ] && err="$err; asm differs ($asm_diff lines)"
      err=$(echo "$err" | cut -c1-200)
      say "  FAIL $name ($err)"
      [ -n "$first" ] && say "       first-diff: $first"
      c_fail=$((c_fail + 1)); FAILS=$((FAILS + 1))
    fi
    echo "$name$TAB$ir_eq$TAB$asm_eq$TAB$asm_lines$TAB$asm_sha$TAB$ir_diff$TAB$asm_diff$TAB$first$TAB$emit_ms$TAB$err" >> "$RES/s1_canonical.tsv"
  done
  CANON_N=$((c_ir_ok + c_fail))
  say "      canonical: IR $c_ir_ok/$CANON_N, asm $c_asm_ok/$CANON_N byte-identical (total $c_lines asm lines)"
  meta canonical_cases "$CANON_N"
  meta canonical_ir_equal "$c_ir_ok"
  meta canonical_asm_equal "$c_asm_ok"
  meta canonical_asm_lines "$c_lines"
fi
meta stage_s1_canonical_ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
say ""
# ========================================================================
# [4/4] s2_selfapply：stage1 编译自身（stage2 探针）+ 逐模块探针 + 缺口普查
# ========================================================================
say "[4/4] s2_selfapply: stage1 tries to compile its own amalgamated source (stage2 probe)"
STAGE_T0=$(now_ns)
echo "id${TAB}target${TAB}mode${TAB}rc${TAB}asm_bytes${TAB}elapsed_ms${TAB}first_error" > "$RES/s2_probes.tsv"
SELF_NATIVE_RC=; SELF_NATIVE_BYTES=0; SELF_NATIVE_ERR=
SELF_CANON_RC=; SELF_CANON_BYTES=0; SELF_CANON_ERR=
SELF_AUTO_RC=; SELF_AUTO_BYTES=0; SELF_AUTO_ERR=
PROBE_RC=0; PROBE_BYTES=0; PROBE_ERR=
PROBE_INCONSISTENT=0

run_probe() {
  local id=$1 target=$2 mode=$3 outp=$4 rel=$5 t0 t1 bytes el
  rm -f "$outp"
  t0=$(now_ns)
  if [ "$mode" = "native" ]; then
    "$BIN" "$target" "$outp" 2> "$WORK/probe.err"
  else
    "$BIN" "$target" "$outp" "--mode=$mode" 2> "$WORK/probe.err"
  fi
  PROBE_RC=$?
  t1=$(now_ns)
  el=$(( (t1 - t0) / 1000000 ))
  bytes=0
  if [ -f "$outp" ]; then bytes=$(wc -c < "$outp"); fi
  PROBE_ERR=$(first_line "$WORK/probe.err" | cut -c1-200)
  PROBE_BYTES=$bytes
  echo "$id$TAB$rel$TAB$mode$TAB$PROBE_RC$TAB$bytes$TAB$el$TAB$PROBE_ERR" >> "$RES/s2_probes.tsv"
  # 状态自洽：要么成功产出 asm（进展），要么 rc=2 且无产物（fail-closed）。其它 = 静默产物或崩溃。
  if [ "$PROBE_RC" = "0" ] && [ "$bytes" -gt 0 ]; then
    :
  elif [ "$PROBE_RC" = "2" ] && [ "$bytes" = "0" ]; then
    :
  else
    PROBE_INCONSISTENT=$((PROBE_INCONSISTENT + 1))
    say "  WARN: probe $id inconsistent state (rc=$PROBE_RC asm=${bytes}B) <- $PROBE_ERR"
  fi
  return 0
}

run_probe "self:native" "$AMALG" native "$WORK/self_native.s" "pa_compiler_src.py"
SELF_NATIVE_RC=$PROBE_RC; SELF_NATIVE_BYTES=$PROBE_BYTES; SELF_NATIVE_ERR=$PROBE_ERR
run_probe "self:canonical" "$AMALG" canonical "$WORK/self_canonical.s" "pa_compiler_src.py"
SELF_CANON_RC=$PROBE_RC; SELF_CANON_BYTES=$PROBE_BYTES; SELF_CANON_ERR=$PROBE_ERR
run_probe "self:auto" "$AMALG" auto "$WORK/self_auto.s" "pa_compiler_src.py"
SELF_AUTO_RC=$PROBE_RC; SELF_AUTO_BYTES=$PROBE_BYTES; SELF_AUTO_ERR=$PROBE_ERR
say "      self:native    rc=$SELF_NATIVE_RC asm=${SELF_NATIVE_BYTES}B <- $SELF_NATIVE_ERR"
say "      self:canonical rc=$SELF_CANON_RC asm=${SELF_CANON_BYTES}B <- $SELF_CANON_ERR"
say "      self:auto      rc=$SELF_AUTO_RC asm=${SELF_AUTO_BYTES}B <- $SELF_AUTO_ERR"

# 逐模块探针：selfhost/ 每个独立模块单独试编译（native 档），记录首个拒绝原因。
# R39 拆分后 asm_*.py / lower_*.py 是拼接段而非独立模块（单独编译必然缺符号），
# 其整体由 [1] 的 amalgamation 构建覆盖，故不逐段探测。
# R43：拆分段不是独立模块；module-build（from X import）用的整模块文件由 manifest 生成。
MODPROBE=$WORK/modprobe
mkdir -p "$MODPROBE"
python3 "$ROOT/tools/selfhost_manifest.py" --emit-modules "$MODPROBE" || failrun "module amalgamation failed"
SELF_MODULES="lexer parser desugar frontend typecheck pa_compiler"
mod_total=0; mod_rej=0
for m in $SELF_MODULES; do
  if [ "$m" = "pa_compiler" ]; then
    # pa_compiler 不是独立可编译单元（无 import 的拼接段）；保留 fail-closed 探针。
    f=$ROOT/src/driver/pa_compiler.py
  else
    f=$MODPROBE/$m.py
  fi
  [ -f "$f" ] || continue
  mod_total=$((mod_total + 1))
  run_probe "module:$m.py" "$f" native "$WORK/mod_$m.s" "selfhost/$m.py"
  if [ "$PROBE_RC" = "2" ] && [ "$PROBE_BYTES" = "0" ]; then mod_rej=$((mod_rej + 1)); fi
  say "      module:$m.py rc=$PROBE_RC <- $PROBE_ERR"
done
say "      modules: $mod_rej/$mod_total fail-closed rejected"

S2_REACHED=0
if [ "$SELF_NATIVE_RC" = "0" ] && [ "$SELF_NATIVE_BYTES" -gt 0 ]; then S2_REACHED=1; fi
if [ "$S2_REACHED" = "1" ]; then
  say "      => stage2_reached=yes (stage1 compiled the compiler source)"
else
  say "      => stage2_reached=no：stage1 拒绝编译自身（fail-closed，无静默产物），缺口见 census"
fi
if [ "$PROBE_INCONSISTENT" != "0" ]; then FAILS=$((FAILS + PROBE_INCONSISTENT)); fi
meta selfapply_native_rc "$SELF_NATIVE_RC"
meta selfapply_native_bytes "$SELF_NATIVE_BYTES"
meta selfapply_canonical_rc "$SELF_CANON_RC"
meta selfapply_auto_rc "$SELF_AUTO_RC"
meta selfapply_modules_total "$mod_total"
meta selfapply_modules_rejected "$mod_rej"
meta stage2_reached "$S2_REACHED"
meta stage_s2_selfapply_ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"

# ---------- 缺口普查（CPython ast 静态统计；只用于「差什么」，不参与判定） ----------
CENSUS_T0=$(now_ns)
python3 - "$AMALG" "$RES/census.json" <<'PY'
import ast
import json
import sys
from collections import Counter

path, out = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as f:
    src = f.read()
tree = ast.parse(src)
c = Counter(type(n).__name__ for n in ast.walk(tree))
# pa_compiler.py 的 Native 后端（stage1 前端）已实现的注解子集：int/float/str/None/list[int]
SUPPORTED_ANN = {"int", "float", "str", "None", "list[int]"}
UNSUP_NODES = {
    "ClassDef": "class definition",
    "Import": "import",
    "ImportFrom": "import",
    "Try": "try/except",
    "TryStar": "try/except",
    "With": "with",
    "AsyncWith": "with",
    "Raise": "raise",
    "Assert": "assert",
    "Delete": "del",
    "Global": "global",
    "Nonlocal": "nonlocal",
    "Lambda": "lambda",
    "JoinedStr": "f-string",
    "FormattedValue": "f-string",
    "ListComp": "comprehension",
    "SetComp": "comprehension",
    "DictComp": "comprehension",
    "GeneratorExp": "generator expression",
    "Dict": "dict literal",
    "Tuple": "tuple",
    "Slice": "slice",
    "Starred": "starred/packed argument",
    "Yield": "generator",
    "YieldFrom": "generator",
    "Await": "await",
    "AsyncFunctionDef": "async def",
    "Match": "match",
}
unsup_nodes = {k: c[k] for k in UNSUP_NODES if c.get(k)}
unsup_total = sum(unsup_nodes.values())

first = None
best = None
for n in ast.walk(tree):
    if type(n).__name__ in UNSUP_NODES:
        key = (getattr(n, "lineno", 10 ** 9), getattr(n, "col_offset", 0))
        if best is None or key < best:
            best = key
            first = n
first_info = None
if first is not None:
    ln = getattr(first, "lineno", 0)
    body = src.split(chr(10))
    text = body[ln - 1].strip() if 0 < ln <= len(body) else ""
    first_info = {
        "line": ln,
        "col": getattr(first, "col_offset", 0),
        "node": type(first).__name__,
        "reason": UNSUP_NODES[type(first).__name__],
        "source": text[:160],
    }

anns = Counter()
for n in ast.walk(tree):
    targets = []
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for a in list(n.args.posonlyargs) + list(n.args.args) + list(n.args.kwonlyargs):
            if a.annotation is not None:
                targets.append(a.annotation)
        if n.returns is not None:
            targets.append(n.returns)
    elif isinstance(n, ast.AnnAssign):
        targets.append(n.annotation)
    for a in targets:
        try:
            anns[ast.unparse(a)] += 1
        except Exception:
            anns["<unparse-failed>"] += 1
ann_total = sum(anns.values())
ann_unsup = {k: v for k, v in anns.items() if k not in SUPPORTED_ANN}
ann_supported = ann_total - sum(ann_unsup.values())

calls = Counter()
attrs = Counter()
for n in ast.walk(tree):
    if isinstance(n, ast.Call):
        f = n.func
        if isinstance(f, ast.Name):
            calls[f.id] += 1
        elif isinstance(f, ast.Attribute):
            try:
                attrs[ast.unparse(f)] += 1
            except Exception:
                pass
notable_keys = ["open", "input", "print", "len", "range", "ord", "chr", "str",
                "int", "float", "isinstance", "sorted", "enumerate", "list", "dict", "set"]
notable = {k: calls[k] for k in notable_keys if calls.get(k)}
attr_keys = ["sys.argv", "sys.exit", "sys.stderr", "sys.stdout", "time.perf_counter",
             "time.time", "os.environ", "os.path.join"]
notable_attrs = {k: attrs[k] for k in attr_keys if attrs.get(k)}
method_tail = Counter()
for k, v in attrs.items():
    method_tail[k.rsplit(".", 1)[-1]] += v
io_methods = {}
for k in ["write", "read", "close", "append", "extend", "format", "join", "split",
          "strip", "find", "rfind", "replace", "startswith", "endswith"]:
    if method_tail.get(k):
        io_methods[k] = method_tail[k]

max_arity = 0
over6 = 0
with_defaults = 0
decorated = 0
vararg = 0
kwonly = 0
for n in ast.walk(tree):
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        a = n.args
        arity = len(a.posonlyargs) + len(a.args)
        if arity > max_arity:
            max_arity = arity
        if arity > 6:
            over6 += 1
        if len(a.defaults) > 0 or any(d is not None for d in a.kw_defaults):
            with_defaults += 1
        if len(n.decorator_list) > 0:
            decorated += 1
        if a.vararg is not None or a.kwarg is not None:
            vararg += 1
        if len(a.kwonlyargs) > 0:
            kwonly += 1
while_else = sum(1 for n in ast.walk(tree) if isinstance(n, ast.While) and n.orelse)
for_else = sum(1 for n in ast.walk(tree) if isinstance(n, ast.For) and n.orelse)

doc = {
    "path": path,
    "lines": len(src.splitlines()),
    "ast_nodes": sum(c.values()),
    "functions": c.get("FunctionDef", 0),
    "classes": c.get("ClassDef", 0),
    "unsupported_nodes": unsup_nodes,
    "unsupported_total": unsup_total,
    "first_unsupported_source_order": first_info,
    "annotations": {
        "total": ann_total,
        "supported": ann_supported,
        "unsupported": sum(ann_unsup.values()),
        "unsupported_kinds": ann_unsup,
    },
    "calls": {"top": calls.most_common(25), "notable_builtin": notable},
    "attr_chains": {"notable": notable_attrs, "top": attrs.most_common(25)},
    "runtime_api": {"calls": notable, "attr_chains": notable_attrs, "io_methods": io_methods},
    "params": {"max_arity": max_arity, "funcs_over_6_params": over6,
               "with_defaults": with_defaults, "decorated": decorated,
               "vararg_or_kwarg": vararg, "kwonly": kwonly},
    "loop_else": {"while_else": while_else, "for_else": for_else},
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(doc, f, ensure_ascii=False, indent=2)
    f.write(chr(10))
print("  census: lines=%d classes=%d functions=%d unsupported_nodes=%d (%s)" % (
    doc["lines"], doc["classes"], doc["functions"], unsup_total,
    ", ".join("%s=%d" % (k, v) for k, v in sorted(unsup_nodes.items(), key=lambda kv: -kv[1])[:6])))
print("  census: annotations unsupported=%d/%d (%s)" % (
    sum(ann_unsup.values()), ann_total,
    ", ".join("%s=%d" % (k, v) for k, v in sorted(ann_unsup.items(), key=lambda kv: -kv[1])[:6])))
print("  census: builtins=%s | io_methods=%s" % (
    (",".join("%s=%d" % (k, v) for k, v in notable.items()) or "-"),
    (",".join("%s=%d" % (k, v) for k, v in io_methods.items()) or "-")))
if first_info:
    print("  census: first unsupported (source order) line %d %s -- %s: %s" % (
        first_info["line"], first_info["node"], first_info["reason"], first_info["source"]))
PY
meta census_ms "$(( ($(now_ns) - CENSUS_T0) / 1000000 ))"
say ""
# ========================================================================
# 汇总：JSON（每步耗时 / 产物 sha / diff 状态 / verdict）
# ========================================================================
JSON_T0=$(now_ns)
python3 - "$WORK" "$JSON_PATH" <<'PY'
import datetime
import json
import os
import sys

work, out = sys.argv[1], sys.argv[2]
res = os.path.join(work, "results")


def read_kv(name):
    d = {}
    p = os.path.join(res, name)
    if not os.path.exists(p):
        return d
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip(chr(10))
            if not line:
                continue
            parts = line.split(chr(9), 1)
            d[parts[0]] = parts[1] if len(parts) > 1 else ""
    return d


def read_table(name):
    p = os.path.join(res, name)
    rows = []
    if not os.path.exists(p):
        return rows
    with open(p, encoding="utf-8") as f:
        lines = [x.rstrip(chr(10)) for x in f]
    lines = [x for x in lines if x]
    if not lines:
        return rows
    hdr = lines[0].split(chr(9))
    for line in lines[1:]:
        parts = line.split(chr(9))
        if len(parts) < len(hdr):
            parts = parts + [""] * (len(hdr) - len(parts))
        rows.append(dict(zip(hdr, parts)))
    return rows


def as_int(row, key):
    v = row.get(key, "0")
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def avg_int(rows, key):
    if not rows:
        return 0
    return int(round(sum(as_int(r, key) for r in rows) / float(len(rows))))


meta = read_kv("meta.tsv")
build = read_kv("s1_build.tsv")
cases = read_table("s1_cases.tsv")
canon = read_table("s1_canonical.tsv")
probes = read_table("s2_probes.tsv")
census = {}
census_path = os.path.join(res, "census.json")
if os.path.exists(census_path):
    with open(census_path, encoding="utf-8") as f:
        census = json.load(f)


def probe(pid):
    for p in probes:
        if p.get("id") == pid:
            return p
    return {}


def num_kv(d, keys):
    o = {}
    for k in keys:
        if k in d:
            try:
                o[k] = int(d[k])
            except ValueError:
                o[k] = d[k]
    return o


n_cases = len(cases)
n_pass = sum(1 for c in cases if c.get("ok") == "1")
case_fail = n_cases - n_pass
min_required = min(5, n_cases) if n_cases else 5
build_ok = build.get("build_ok") == "1"
build_det = build.get("deterministic") == "1"
functional_ok = n_cases > 0 and n_pass == n_cases and n_cases >= min_required
canonical_skipped = meta.get("canonical_skipped") == "1"
canon_ir_ok = sum(1 for c in canon if c.get("ir_equal") == "1")
canon_asm_ok = sum(1 for c in canon if c.get("asm_equal") == "1")
canonical_ok = None
if canon:
    canonical_ok = canon_ir_ok == len(canon) and canon_asm_ok == len(canon)
self_native = probe("self:native")
self_canonical = probe("self:canonical")
self_auto = probe("self:auto")
stage2_reached = self_native.get("rc") == "0" and as_int(self_native, "asm_bytes") > 0
reached = "stage0"
if build_ok and functional_ok:
    reached = "stage1"
if stage2_reached:
    reached = "stage2"
module_probes = [p for p in probes if p.get("id", "").startswith("module:")]
module_rejected = [p for p in module_probes
                   if p.get("rc") == "2" and as_int(p, "asm_bytes") == 0]

unsup_nodes = census.get("unsupported_nodes", {})
ann = census.get("annotations", {})
gap = {
    "amalgamated_lines": census.get("lines"),
    "amalgamated_ast_nodes": census.get("ast_nodes"),
    "functions": census.get("functions"),
    "classes": census.get("classes"),
    "unsupported_nodes_total": census.get("unsupported_total"),
    "top_unsupported_nodes": sorted(unsup_nodes.items(), key=lambda kv: -kv[1])[:12],
    "annotations_total": ann.get("total"),
    "annotations_supported": ann.get("supported"),
    "annotations_unsupported": ann.get("unsupported"),
    "top_unsupported_annotations": sorted(ann.get("unsupported_kinds", {}).items(),
                                          key=lambda kv: -kv[1])[:12],
    "first_unsupported_source_order": census.get("first_unsupported_source_order"),
    "runtime_api_required": census.get("runtime_api", {}),
    "params": census.get("params", {}),
}

def probe_row(p):
    return {"probe": p.get("id"), "rc": p.get("rc"),
            "asm_bytes": as_int(p, "asm_bytes"),
            "elapsed_ms": as_int(p, "elapsed_ms"),
            "first_error": p.get("first_error", "")}

verdict = {
    "reached_stage": reached,
    "stage2_reached": stage2_reached,
    "stage2_status": ("self-apply works" if stage2_reached else
                      "blocked: stage1 cannot compile the compiler source (fail-closed, no silent asm)"),
    "stage1": {
        "build_ok": build_ok,
        "build_deterministic": build_det,
        "functional_ok": functional_ok,
        "functional_pass": "%d/%d" % (n_pass, n_cases),
        "functional_min_required": min_required,
        "canonical_byte_identical": canonical_ok,
        "canonical_ir": ("%d/%d" % (canon_ir_ok, len(canon))) if canon else "skipped",
        "canonical_asm": ("%d/%d" % (canon_asm_ok, len(canon))) if canon else "skipped",
        "canonical_skipped": canonical_skipped,
        "canonical_skip_reason": meta.get("canonical_skip_reason", ""),
    },
    "stage2_probes": [probe_row(p) for p in probes if p.get("id", "").startswith("self:")],
    "module_probes": {"total": len(module_probes), "rejected_fail_closed": len(module_rejected),
                      "detail": [probe_row(p) for p in module_probes]},
    "gap_census": gap,
    "next_steps": [
        "native/canonical 子集需要文件 I/O（open/read/write）+ argv，编译器才能读源码/写 .s",
        "native 子集需要 str 下标/切片（或 token 化以 list[int] 承载字节），否则无法词法分析",
        "编译器源码需要 class/dict/tuple/import/异常（当前 fail-closed 拒绝），或改用无类/无 dict 的源码风格",
        "多模块（import）与长跑内存管理（RC）是 stage2 规模化前置",
    ],
}

env = dict(meta)
env.update(num_kv(meta, [
    "stage_s1_build_ms", "stage_s1_functional_ms", "stage_s1_canonical_ms",
    "stage_s2_selfapply_ms", "census_ms", "functional_cases", "functional_pass",
    "functional_fail", "functional_cpython_ok", "functional_stage0_ok",
    "functional_deterministic", "functional_asm_lines", "canonical_cases",
    "canonical_ir_equal", "canonical_asm_equal", "canonical_asm_lines",
    "selfapply_native_rc", "selfapply_native_bytes", "selfapply_canonical_rc",
    "selfapply_auto_rc", "selfapply_modules_total", "selfapply_modules_rejected",
    "stage2_reached",
]))

doc = {
    "schema": 1,
    "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "tool": "tools/bootstrap_fixedpoint.sh",
    "docs": "docs/arch/75-r31-fixedpoint.md",
    "env": env,
    "stages": {
        "s1_build": dict(build, **num_kv(build, [
            "amalgamate_ms", "amalgamated_lines", "amalgamated_bytes", "build_ms",
            "rebuild_ms", "binary_bytes", "deterministic", "cli_usage_rc", "build_ok",
        ])),
        "s1_functional": {
            "summary": {
                "total": n_cases,
                "pass": n_pass,
                "fail": case_fail,
                "min_required": min_required,
                "cpython_ok": sum(1 for c in cases if c.get("out_cpython") == "1"),
                "stage0_ok": sum(1 for c in cases if c.get("out_stage0") == "1"),
                "deterministic": sum(1 for c in cases if c.get("deterministic") == "1"),
                "avg_compile_us": avg_int(cases, "compile_us"),
                "avg_cc_ms": avg_int(cases, "cc_ms"),
                "avg_run_ms": avg_int(cases, "run_ms"),
                "total_asm_lines": sum(as_int(c, "asm_lines") for c in cases),
            },
            "cases": cases,
        },
        "s1_canonical": {
            "skipped": canonical_skipped,
            "skip_reason": meta.get("canonical_skip_reason", ""),
            "summary": {
                "total": len(canon),
                "ir_equal": canon_ir_ok,
                "asm_equal": canon_asm_ok,
                "total_asm_lines": sum(as_int(c, "asm_lines") for c in canon),
            },
            "cases": canon,
        },
        "s2_selfapply": {
            "stage2_reached": stage2_reached,
            "probes": probes,
        },
        "gap_census": census,
    },
    "verdict": verdict,
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(doc, f, ensure_ascii=False, indent=2)
    f.write(chr(10))

print("json: " + out)
print("verdict: reached_stage=" + reached + " stage2_reached=" + str(stage2_reached).lower())
print("  stage1: build=%s deterministic=%s functional=%d/%d canonical_asm=%s" % (
    "ok" if build_ok else "FAIL", "ok" if build_det else "FAIL",
    n_pass, n_cases,
    ("skipped" if canonical_skipped else
     (("%d/%d" % (canon_asm_ok, len(canon))) if canon else "n/a"))))
print("  stage2: self-apply native rc=%s asm_bytes=%d | modules %d/%d fail-closed rejected" % (
    str(self_native.get("rc")), as_int(self_native, "asm_bytes"),
    len(module_rejected), len(module_probes)))
if not stage2_reached:
    print("  first blocker: " + self_native.get("first_error", "?"))
PY
JSON_MS=$(( ($(now_ns) - JSON_T0) / 1000000 ))

# ---------- 收尾汇总 ----------
say "========================================================================"
say "summary"
say "  [1] s1_build      : ${BIN_BYTES}B sha256=${BIN_SHA:0:16}... build=${BUILD_MS}ms deterministic=$BUILD_DET"
say "  [2] s1_functional : pass=$f_pass/$N_CASES (cpython=$f_cp stage0=$f_s0 det=$f_det)"
if [ "$CANON_SKIP" = "1" ]; then
  say "  [3] s1_canonical  : SKIPPED ($CANON_SKIP_REASON)"
else
  say "  [3] s1_canonical  : IR $c_ir_ok/$CANON_N asm $c_asm_ok/$CANON_N byte-identical"
fi
say "  [4] s2_selfapply : self:native rc=$SELF_NATIVE_RC (asm ${SELF_NATIVE_BYTES}B); modules $mod_rej/$mod_total rejected; stage2_reached=$S2_REACHED"
say "  json            : $JSON_PATH"
say "  docs            : docs/arch/75-r31-fixedpoint.md"
if [ "$FAILS" != "0" ]; then
  say "RESULT: FAIL ($FAILS failure points)"
  exit 1
fi
say "RESULT: OK（stage1 验证通过；stage2 探针状态自洽）"
exit 0
