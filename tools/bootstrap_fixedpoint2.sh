#!/usr/bin/env bash
# Fixed-point bootstrap harness: compare gen-1 and gen-2 compiler asm outputs
# byte-for-byte, and verify gen-2 vs gen-3 linked binaries plus runtime parity.
#
# Determinism contract:
#   * Both generations compile the exact same absolute input path and bytes
#     (asm embeds __file__, .Ldbfile, .file 1, and string hashes).
#   * Inherited PYADAMAS_* env vars are cleared before running.
#   * Each generation uses an isolated --cache root and runs with cwd=$ROOT.
#   * Assembly uses a fixed intermediate .o path so random temp names never
#     enter .symtab.
#
# Exit codes: 0 verified, 3 not ready (fail-closed), 1 failure, 2 arg/env error.
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
TAB='	'

STAGE0=${BOOTSTRAP_STAGE0:-}
RT_O=${BOOTSTRAP_RT_O:-}
OLEVEL=-O0
MODE=canonical
AMALGAM=
STANDALONE=0
STANDALONE_FP=
GUARD_PID=
FP_AS=as
guard_wait() {
  if [ -n "$GUARD_PID" ]; then
    local rc=0
    wait "$GUARD_PID" || rc=$?
    GUARD_PID=
    return "$rc"
  fi
}
EXTRA_SRCS=()
SMOKE_CASE="$ROOT/tests/compiler/e2e_cases/rec_fact.py"
CORPUS_DIR=
CORPUS_LIMIT=8
CC_FLAGS=-O0
WORK=
WORK_GIVEN=0
KEEP=0
JSON_PATH=
SELFTEST=0
EXPECT_NOT_READY=0
REQUIRE_FP=0
FAILS=0
FIXEDPOINT=0
EQUIV=0
NO_EQUIV=0
EQUIV_MODE=auto
EQUIV_E2E=-1
EQUIV_BENCH=-1
FULL_EQUIV=0
CACHE_DIR_ARG=
NO_CACHE=0
KEEP_ON_FAIL=0
INJECT_DIFF=
EQ_TOTAL=0; EQ_COMPARED=0; EQ_DIFF=0; EQ_SKIP=0; EQ_ASM_DIFF=0
EQ_REJECTED=0
FP_FP=
FP_CACHE_FILE=

die() { echo "bootstrap_fixedpoint2: $*" >&2; exit 2; }
failrun() { echo "bootstrap_fixedpoint2: $*" >&2; exit 1; }
say() { echo "$*"; }
EQ_JOBS=${CHECKALL_EQ_JOBS:-1}
[[ $EQ_JOBS =~ ^[1-9][0-9]*$ ]] || die "invalid CHECKALL_EQ_JOBS"
# A complete compiler AST survives until codegen. Avoid tracing it repeatedly.
# Never export this threshold to user programs, the oracle or the stage1 guard.
SELF_GC_MB=${CHECKALL_SELF_GC_MB:-2048}
[[ $SELF_GC_MB =~ ^[1-9][0-9]*$ ]] || die "invalid CHECKALL_SELF_GC_MB"
# Only the three whole-compiler invocations receive this setting. Require
# a real worker report, not merely an option accepted by an old compiler.
CODEGEN_JOBS=${CHECKALL_CODEGEN_JOBS:-1}
[[ $CODEGEN_JOBS =~ ^[1-8]$ ]] || die "invalid CHECKALL_CODEGEN_JOBS"
record_workers() {
  local phase=$1 log=$2 evidence
  if [ "$CODEGEN_JOBS" -gt 1 ]; then
    evidence=$(grep -E "^parallel codegen: $CODEGEN_JOBS workers, [1-9][0-9]* functions, weighted=[0-9]+$" "$log") || failrun "missing parallel codegen proof: $phase"
    say "      $phase: $evidence"
    meta "$phase.codegen_trace" "$evidence"
    evidence=$(grep -E "^parallel lower: $CODEGEN_JOBS workers, [1-9][0-9]* functions$" "$log") || failrun "missing parallel lower proof: $phase"
    say "      $phase: $evidence"
    meta "$phase.lower_trace" "$evidence"
    evidence=$(grep -E "^parallel parse: $CODEGEN_JOBS processes, [1-9][0-9]* statements$" "$log") || failrun "missing parallel parser proof: $phase"
    say "      $phase: $evidence"
    meta "$phase.parse_trace" "$evidence"
  fi
  meta "$phase.codegen_jobs" "$CODEGEN_JOBS"
}
record_assembler() {
  local phase=$1 log=$2 evidence
  if [ "$FP_AS" = clang ] && [ "$CODEGEN_JOBS" -gt 1 ]; then
    evidence=$(grep -E "^parallel assembler: $CODEGEN_JOBS jobs, [1-9][0-9]* functions, " "$log") || failrun "missing assembler proof: $phase"
    say "      $phase: $evidence"
    meta "$phase.assembler_trace" "$evidence"
  fi
}
now_ns() { date +%s%N; }
sha_of() { sha256sum "$1" | cut -d' ' -f1; }
first_line() { head -1 "$1" 2>/dev/null | cut -c1-220; }

usage() {
  echo "用法：bash tools/bootstrap_fixedpoint2.sh [--stage0 PATH] [--rt-o PATH] [--o-level LVL]"
  echo "        [--mode canonical|native|auto] [--amalgam PATH] [--extra-src PATH]... [--smoke-case PATH]"
  echo "        [--corpus DIR] [--corpus-limit N] [--cc-flags FLAGS]"
  echo "        [--work DIR] [--keep] [--json PATH] [--selftest] [--expect-not-ready] [--require-fixedpoint]"
  echo "        [--fixedpoint] [--full-equiv] [--equiv-e2e N] [--equiv-bench N] [--equiv-mode M] [--no-equiv]"
  echo "        [--integrated-as] [--standalone] [--cache-dir DIR] [--no-cache] [--keep-on-fail] [--inject-diff p2|bin|equiv]"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --stage0) [ $# -ge 2 ] || die "missing value for --stage0"; STAGE0=$2; shift 2 ;;
    --rt-o) [ $# -ge 2 ] || die "missing value for --rt-o"; RT_O=$2; shift 2 ;;
    --o-level) [ $# -ge 2 ] || die "missing value for --o-level"; OLEVEL=$2; shift 2 ;;
    --mode) [ $# -ge 2 ] || die "missing value for --mode"; MODE=$2; shift 2 ;;
    --amalgam) [ $# -ge 2 ] || die "missing value for --amalgam"; AMALGAM=$2; shift 2 ;;
    --extra-src) [ $# -ge 2 ] || die "missing value for --extra-src"; EXTRA_SRCS+=("$2"); shift 2 ;;
    --smoke-case) [ $# -ge 2 ] || die "missing value for --smoke-case"; SMOKE_CASE=$2; shift 2 ;;
    --corpus) [ $# -ge 2 ] || die "missing value for --corpus"; CORPUS_DIR=$2; shift 2 ;;
    --corpus-limit) [ $# -ge 2 ] || die "missing value for --corpus-limit"; CORPUS_LIMIT=$2; shift 2 ;;
    --cc-flags) [ $# -ge 2 ] || die "missing value for --cc-flags"; CC_FLAGS=$2; shift 2 ;;
    --work) [ $# -ge 2 ] || die "missing value for --work"; WORK=$2; WORK_GIVEN=1; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --json) [ $# -ge 2 ] || die "missing value for --json"; JSON_PATH=$2; shift 2 ;;
    --selftest) SELFTEST=1; shift ;;
    --expect-not-ready) EXPECT_NOT_READY=1; shift ;;
    --require-fixedpoint) REQUIRE_FP=1; shift ;;
    --fixedpoint) FIXEDPOINT=1; shift ;;
    --standalone) STANDALONE=1; shift ;;
    --integrated-as) FP_AS=clang; shift ;;
    --full-equiv) FULL_EQUIV=1; shift ;;
    --equiv-e2e) [ $# -ge 2 ] || die "missing value for --equiv-e2e"; EQUIV_E2E=$2; shift 2 ;;
    --equiv-bench) [ $# -ge 2 ] || die "missing value for --equiv-bench"; EQUIV_BENCH=$2; shift 2 ;;
    --equiv-mode) [ $# -ge 2 ] || die "missing value for --equiv-mode"; EQUIV_MODE=$2; shift 2 ;;
    --no-equiv) NO_EQUIV=1; shift ;;
    --cache-dir) [ $# -ge 2 ] || die "missing value for --cache-dir"; CACHE_DIR_ARG=$2; shift 2 ;;
    --no-cache) NO_CACHE=1; shift ;;
    --keep-on-fail) KEEP_ON_FAIL=1; shift ;;
    --inject-diff) [ $# -ge 2 ] || die "missing value for --inject-diff"; INJECT_DIFF=$2; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

# Capture optional incremental splice cache before clearing inherited PYADAMAS_*.
TRAIN_SPLICE_CACHE=${PYADAMAS_TRAIN_SPLICE_CACHE:-}
TRAIN_CACHE_ACTIVE=0
if [ -n "$TRAIN_SPLICE_CACHE" ] && [ "$NO_CACHE" = "0" ]; then
  TRAIN_CACHE_ACTIVE=1
fi

case "$MODE" in
  canonical|native|auto) ;;
  *) die "--mode must be canonical|native|auto: $MODE" ;;
esac
case "$CORPUS_LIMIT" in
  ''|*[!0-9]*) die "--corpus-limit must be a non-negative integer: $CORPUS_LIMIT" ;;
esac
case "$EQUIV_MODE" in auto|native|canonical) ;; *) die "--equiv-mode must be auto|native|canonical: $EQUIV_MODE" ;; esac
case "$INJECT_DIFF" in ''|p2|bin|equiv) ;; *) die "--inject-diff must be p2|bin|equiv（仅失败路径自测）: $INJECT_DIFF" ;; esac
for v in "$EQUIV_E2E" "$EQUIV_BENCH"; do
  case "$v" in -1|''|*[!0-9]*) [ "$v" = "-1" ] || die "行为等价参数必须是 0 或正整数: $v" ;; esac
done
if [ "$FIXEDPOINT" = "1" ]; then
  [ "$EQUIV_E2E" = "-1" ] && EQUIV_E2E=12
  [ "$EQUIV_BENCH" = "-1" ] && EQUIV_BENCH=4
  EQUIV=1
  [ "$KEEP" = "0" ] && KEEP_ON_FAIL=1
else
  [ "$EQUIV_E2E" = "-1" ] && EQUIV_E2E=0
  [ "$EQUIV_BENCH" = "-1" ] && EQUIV_BENCH=0
fi
if [ "$FULL_EQUIV" = "1" ]; then
  EQUIV=1; EQUIV_E2E=100000; EQUIV_BENCH=12
fi
[ "$NO_EQUIV" = "1" ] && EQUIV=0
if [ "$FIXEDPOINT" = "1" ] && [ -z "$CACHE_DIR_ARG" ] && [ "$NO_CACHE" = "0" ]; then
  CACHE_DIR_ARG=$ROOT/build/checkall/fixedpoint-cache
fi
[ "$NO_CACHE" = "1" ] && CACHE_DIR_ARG=

# Clear inherited PYADAMAS_* so caller flags cannot alter codegen or cache keys.
# Commands set required toggles explicitly per invocation and log cleared names.
ENV_UNSET=""
for v in $(compgen -e); do
  case "$v" in
    PYADAMAS_*) ENV_UNSET="$ENV_UNSET $v"; unset "$v" ;;
  esac
done
export LC_ALL=C
export TZ=UTC

# Preconditions.
for tool in cc as python3 sha256sum diff cmp wc cut head grep readlink; do
  command -v "$tool" > /dev/null 2>&1 || die "missing required tool: $tool"
done
[ -f "$SMOKE_CASE" ] || die "smoke case not found: $SMOKE_CASE"
if [ "$FP_AS" = clang ]; then
  command -v clang >/dev/null || die "--integrated-as requires clang"
  if [ "$CODEGEN_JOBS" -gt 1 ]; then
    command -v ld >/dev/null || die "span assembly requires ld"
  fi
fi

# Never discover a compiler through another worktree or an old build.
STAGE0=${STAGE0:-"$ROOT/build/native/pyadamas"}
[ -x "$STAGE0" ] || die "build the native compiler first or specify --stage0: $STAGE0"
case "$STAGE0" in
  /*) ;;
  *) STAGE0=$(cd "$(dirname "$STAGE0")" && pwd)/$(basename "$STAGE0") ;;
esac
# Run seed compiler invocations from $ROOT so relative stdlib/sigs lookup is deterministic.
stage0_run() {
  if [ "$FP_AS" = clang ] && [ "$1" = build ] && [ "$CODEGEN_JOBS" -gt 1 ]; then
    ( cd "$ROOT" && PYADAMAS_CC=clang PYADAMAS_AS="python3 bootstrap/span_assembler.py --jobs $CODEGEN_JOBS" "$STAGE0" "$@" )
  elif [ "$FP_AS" = clang ] && [ "$1" = build ]; then
    ( cd "$ROOT" && PYADAMAS_CC=clang PYADAMAS_CC_FLAGS=-fintegrated-as "$STAGE0" "$@" )
  else
    ( cd "$ROOT" && "$STAGE0" "$@" )
  fi
}
if [ -z "$RT_O" ]; then RT_O=$(dirname "$STAGE0")/rt.o; fi
[ -f "$RT_O" ] || die "stage0 runtime object not found: $RT_O（用 --rt-o 指定）"

if [ "$WORK_GIVEN" = "0" ]; then
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/bootstrap-fp2.XXXXXX") || die "mktemp failed"
    # Keep work dir on failure when requested for diff diagnostics.
  cleanup_work() {
    local rc=$?
    guard_wait || :
    [ "$KEEP" = "1" ] && return 0
    if [ "$KEEP_ON_FAIL" = "1" ] && [ "$rc" -ne 0 ] && [ -d "$WORK" ]; then
      say "（失败：保留 work 目录供诊断：$WORK）" >&2
      return 0
    fi
    rm -rf "$WORK"
  }
  trap cleanup_work EXIT
else
  if [ -e "$WORK" ]; then
    [ -d "$WORK" ] || die "work path is not a directory: $WORK"
    [ -z "$(ls -A "$WORK")" ] || die "work dir is not empty: $WORK"
  else
    mkdir -p "$WORK" || die "cannot create work dir: $WORK"
  fi
    # Normalize work dir to an absolute path so both generations compile the same $SRC.
  case "$WORK" in
    /*) ;;
    *) WORK=$(cd "$WORK" && pwd) || die "cannot resolve work dir to absolute path: $WORK" ;;
  esac
  trap 'guard_wait || :' EXIT
fi
if [ -z "$JSON_PATH" ]; then JSON_PATH=${TMPDIR:-/tmp}/bootstrap_fixedpoint2.json; fi
RESULTS=$WORK/results
GEN=$WORK/gen
AMALG_DIR=$WORK/amalgam
BIN_DIR=$WORK/bin
mkdir -p "$RESULTS" "$GEN" "$AMALG_DIR" "$BIN_DIR" "$WORK/cache" || die "cannot create work subdirs: $WORK"
SRC=$AMALG_DIR/pa_compiler_src.py
CACHE0=$WORK/cache/stage0
KV=$RESULTS/kv.tsv
: > "$KV"

meta() { printf '%s%s%s\n' "$1" "$TAB" "$2" >> "$KV"; }

say "bootstrap fixed-point 2 (stage1 -> stage2 -> stage3)"
say "  stage0 : $STAGE0"
say "  rt.o   : $RT_O"
say "  mode   : $MODE   o-level(build stage1): $OLEVEL"
say "  work   : $WORK"
if [ -n "$ENV_UNSET" ]; then say "  env    : 清空继承的 PYADAMAS_* 变量:$ENV_UNSET"; fi
if [ "$FIXEDPOINT" = "1" ]; then
  say "  gate   : --fixedpoint（L5 自动 → P1==P2 + stage2==stage3 + 行为等价）"
fi
say ""

# Cache L5 splice outputs by source digest and verified verdicts by full input digest.
# Failures are never cached.
CACHE_DIR=
if [ -n "$CACHE_DIR_ARG" ]; then
  mkdir -p "$CACHE_DIR_ARG" || die "cannot create cache dir: $CACHE_DIR_ARG"
  CACHE_DIR=$(cd "$CACHE_DIR_ARG" && pwd) || die "cannot resolve cache dir: $CACHE_DIR_ARG"
fi
meta gate.mode "$([ "$FIXEDPOINT" = "1" ] && echo fixedpoint || echo full)"
meta gate.equiv "$EQUIV"
meta gate.equiv_mode "$EQUIV_MODE"
meta gate.equiv_e2e "$EQUIV_E2E"
meta gate.equiv_bench "$EQUIV_BENCH"
meta cache.dir "$CACHE_DIR"
meta cache.enabled "$([ -n "$CACHE_DIR" ] && echo 1 || echo 0)"
meta l5.train_splice_cache "$TRAIN_SPLICE_CACHE"
meta l5.train_splice_active "$TRAIN_CACHE_ACTIVE"
if [ -n "$INJECT_DIFF" ]; then
  say "!! --inject-diff $INJECT_DIFF：仅失败路径自测，结果不写缓存、不产生可信证据"
  meta inject.mode "$INJECT_DIFF"
fi

# Generate or reuse the full compiler splice from tools/selfhost_manifest.py.
l5_source_fingerprint() {
    # Hash all L5 inputs from manifest COMPILER_GROUPS plus manifest and splice itself.
  local f files
  files=$(python3 -c "
import sys
sys.path.insert(0, '$ROOT/tools')
import selfhost_manifest as m
for g in m.COMPILER_GROUPS:
    for f in m.group_files(g):
        print(m.source_path(f))
")
  {
    sha_of "$ROOT/tools/selfhost_splice.py"
    sha_of "$ROOT/tools/selfhost_manifest.py"
    sha_of "$ROOT/tools/compiler_layout.py"
    sha_of "$ROOT/bootstrap/_pa_jobs.cpya"
    for f in $files; do
      sha_of "$f"
    done
  } | sha256sum | cut -d' ' -f1
}
# Include this harness script digest so criteria changes invalidate cached verdicts.
fixedpoint_fingerprint() {
  {
    echo "schema=r48-fixedpoint-2"
    echo "harness_sha=$(sha_of "$ROOT/tools/bootstrap_fixedpoint2.sh")"
    sha_of "$ROOT/bootstrap/verify_reject.py"
    echo "gc_mb=$SELF_GC_MB"
    echo "jobs=$CODEGEN_JOBS"
    if [ "$FP_AS" = clang ] && [ "$CODEGEN_JOBS" -gt 1 ]; then
      sha_of "$ROOT/bootstrap/span_assembler.py"
      ld --version
    fi
    sha_of "$ROOT/bootstrap/_pa_jobs.cpya"
    sha_of "$SMOKE_CASE"
    for f in "$ROOT"/tests/compiler/e2e_cases/*.py "$ROOT"/bench/compare/*.py; do
      [ ! -f "$f" ] || sha_of "$f"
    done
    sha_of "$ROOT/bootstrap/seed.lock"
    sha_of "$ROOT/bootstrap/build.py"
    echo "standalone=$STANDALONE:$STANDALONE_FP"
    echo "stage0_sha=$(sha_of "$STAGE0")"
    echo "rt_o_sha=$(sha_of "$RT_O")"
    echo "amalgam_sha=$AMALG_SHA"
    echo "mode=$MODE"
    echo "o_level=$OLEVEL"
    echo "cc_flags=$CC_FLAGS"
    echo "cc_version=$(cc --version 2>/dev/null | head -1)"
    echo "assembly_driver=$FP_AS:$($FP_AS --version | head -1)"
    echo "as_version=$(as --version 2>/dev/null | head -1)"
    echo "host_arch=$(uname -srm)"
    echo "fixedpoint=$FIXEDPOINT"
    echo "equiv=$EQUIV"
    echo "equiv_mode=$EQUIV_MODE"
    echo "equiv_e2e=$EQUIV_E2E"
    echo "equiv_bench=$EQUIV_BENCH"
    echo "inject=$INJECT_DIFF"
  } | sha256sum | cut -d' ' -f1
}
L5_AUTO=0; L5_FP=; L5_CACHE_HIT=0
if [ "$FIXEDPOINT" = "1" ] && [ "$SELFTEST" = "0" ] && [ -z "$AMALGAM" ]; then
  L5_AUTO=1
  L5_FP=$(l5_source_fingerprint)
  meta l5.source_fingerprint "$L5_FP"
  if [ -n "$CACHE_DIR" ] && [ -s "$CACHE_DIR/l5-$L5_FP.py" ]; then
    AMALGAM=$CACHE_DIR/l5-$L5_FP.py
    L5_CACHE_HIT=1
    say "  L5 : 命中指纹缓存 $AMALGAM"
  else
    L5_ONLY=0
    [ "$TRAIN_CACHE_ACTIVE" = "1" ] && L5_ONLY=1
    say "  L5 : selfhost_splice gen（整个自举编译器拼合件；指纹 $L5_FP；L5-only=$L5_ONLY；增量缓存=$TRAIN_CACHE_ACTIVE）"
    if [ "$TRAIN_CACHE_ACTIVE" = "1" ]; then
      say "  L5 : 增量 rename 缓存 $TRAIN_SPLICE_CACHE"
    fi
    GEN_ARGS=(gen --work "$WORK/l5gen")
    if [ "$EQ_JOBS" -ge 2 ]; then GEN_ARGS+=(--parallel-layers); fi
    [ "$L5_ONLY" = "1" ] && GEN_ARGS+=(--l5-only)
    meta l5.only "$L5_ONLY"
    L5_T0=$(now_ns)
    if [ "$TRAIN_CACHE_ACTIVE" = "1" ]; then
      PYADAMAS_TRAIN_SPLICE_CACHE="$TRAIN_SPLICE_CACHE" python3 "$ROOT/tools/selfhost_splice.py" "${GEN_ARGS[@]}" > "$WORK/l5gen.log" 2>&1
      L5_GEN_RC=$?
    else
      python3 "$ROOT/tools/selfhost_splice.py" "${GEN_ARGS[@]}" > "$WORK/l5gen.log" 2>&1
      L5_GEN_RC=$?
    fi
    if [ "$L5_GEN_RC" -ne 0 ]; then
      tail -6 "$WORK/l5gen.log" >&2
      failrun "L5 拼合失败（tools/selfhost_splice.py gen）：selfhost/ 的 AST/token 校验未通过，fixed-point 无法验证；日志 $WORK/l5gen.log"
    fi
    AMALGAM=$WORK/l5gen/amal/L5_full.py
    [ -s "$AMALGAM" ] || failrun "L5 拼合失败：未产出 $AMALGAM"
    meta l5.gen_ms "$(( ($(now_ns) - L5_T0) / 1000000 ))"
    if [ -n "$CACHE_DIR" ]; then
      cp "$AMALGAM" "$CACHE_DIR/l5-$L5_FP.py.tmp.$$" && mv "$CACHE_DIR/l5-$L5_FP.py.tmp.$$" "$CACHE_DIR/l5-$L5_FP.py" || say "  WARN: L5 缓存写入失败（继续，不影响判据）"
    fi
  fi
  meta l5.auto 1
  meta l5.cache_hit "$L5_CACHE_HIT"
fi

# Internal gate notification. The compiler and guard never inherit the pipe.
if [ -n "${CHECKALL_SPLICE_FD:-}" ]; then
  [[ $CHECKALL_SPLICE_FD =~ ^[0-9]+$ ]] && [ "$CHECKALL_SPLICE_FD" -gt 2 ] || die "bad splice descriptor"
  printf 1 >&"$CHECKALL_SPLICE_FD" || failrun "cannot notify gate"
  exec {CHECKALL_SPLICE_FD}>&-
  unset CHECKALL_SPLICE_FD
fi

STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
meta started_at "$STARTED_AT"
meta tool tools/bootstrap_fixedpoint2.sh
meta docs docs/arch/94-r40-stage2-prep.md
meta kind "$([ "$SELFTEST" = "1" ] && echo selftest || echo stage2-fixedpoint)"
meta stage0_path "$STAGE0"
meta stage0_sha256 "$(sha_of "$STAGE0")"
meta stage0_version "$(stage0_run --help 2>&1 | head -1)"
meta rt_o_path "$RT_O"
meta rt_o_sha256 "$(sha_of "$RT_O")"
meta o_level "$OLEVEL"
meta mode "$MODE"
meta cc_flags "$CC_FLAGS"
meta host_arch "$(uname -srm)"
meta nproc "$(nproc 2>/dev/null || echo unknown)"
meta cc_version "$(cc --version 2>/dev/null | head -1)"
meta as_version "$(as --version 2>/dev/null | head -1)"
meta git_head "$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
meta git_dirty_files "$(git -C "$ROOT" status --porcelain 2>/dev/null | wc -l)"
meta work_dir "$WORK"
meta json_path "$JSON_PATH"
meta env_unset "$(echo "$ENV_UNSET" | cut -c2-)"
meta assembly_driver "$FP_AS"
meta smoke_case "$SMOKE_CASE"
meta selftest "$SELFTEST"

# Assemble to a fixed .o path before linking so gcc temp names do not enter .symtab.
ASSEMBLE_ERR=0
LINK_ERR=0
assemble_and_link() {
  local in=$1 out=$2 i
  local -a objects=("$GEN/prog.o")
  ASSEMBLE_ERR=0; LINK_ERR=0
  if [ "$FP_AS" = clang ] && [ "$CODEGEN_JOBS" -gt 1 ] && [ "${3:-}" = compiler ]; then
    python3 "$ROOT/bootstrap/span_assembler.py" --parts --jobs "$CODEGEN_JOBS" -o "$GEN/prog.o" "$in" 2> "$GEN/as.err" || { ASSEMBLE_ERR=1; return 1; }
    objects=()
    for ((i=0; i<CODEGEN_JOBS; i++)); do objects+=("$GEN/prog.o.$i"); done
  elif [ "$FP_AS" = clang ]; then
    clang -c -integrated-as -x assembler -o "$GEN/prog.o" "$in" 2> "$GEN/as.err" || { ASSEMBLE_ERR=1; return 1; }
  elif ! as --64 -o "$GEN/prog.o" "$in" 2> "$GEN/as.err"; then
    ASSEMBLE_ERR=1; return 1
  fi
  if ! cc $CC_FLAGS -o "$GEN/prog.bin" "${objects[@]}" "$RT_O" -lm -lpthread -ldl 2> "$GEN/cc.err"; then LINK_ERR=1; return 1; fi
  cp "$GEN/prog.bin" "$out" || return 1
  return 0
}

# Accept only rc=0 with non-empty asm, or rc=2 with an empty file (fail-closed).
classify_state() {
  local rc=$1 f=$2 bytes=0 state=broken
  [ -f "$f" ] && bytes=$(wc -c < "$f")
  if [ "$rc" = "0" ] && [ "$bytes" -gt 0 ]; then state=accepted
  elif [ "$rc" = "2" ] && [ "$bytes" = "0" ]; then state=blocked
  fi
  echo "$state"
}
# Behavioral equivalence: compare stdout and exit code of gen-1 vs gen-2 outputs.
EQUIV_TIMEOUT=${EQUIV_TIMEOUT:-120}
RC_STATE=; RC_RC1=; RC_RC2=; RC_OUT_EQ=0; RC_RC_EQ=0; RC_ERR=
behavior_cmp() {
  local asm1=$1 asm2=$2
  RC_STATE=skip; RC_RC1=; RC_RC2=; RC_OUT_EQ=0; RC_RC_EQ=0; RC_ERR=
  mkdir -p "$WORK/run" || { RC_STATE=broken; RC_ERR="cannot create $WORK/run"; return 0; }
  if ! assemble_and_link "$asm1" "$GEN/eq_b1.bin"; then
    RC_STATE=link_s1; RC_ERR="as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err")"; return 0
  fi
  if ! assemble_and_link "$asm2" "$GEN/eq_b2.bin"; then
    RC_STATE=link_s2; RC_ERR="as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err")"; return 0
  fi
  ( cd "$WORK/run" && timeout "$EQUIV_TIMEOUT" "$GEN/eq_b1.bin" > "$GEN/eq_r1.out" 2> "$GEN/eq_r1.err" )
  RC_RC1=$?
  ( cd "$WORK/run" && timeout "$EQUIV_TIMEOUT" "$GEN/eq_b2.bin" > "$GEN/eq_r2.out" 2> "$GEN/eq_r2.err" )
  RC_RC2=$?
  [ "$INJECT_DIFF" = "equiv" ] && printf 'INJECTED-EQUIV-DIFF\n' >> "$GEN/eq_r2.out"
  cmp -s "$GEN/eq_r1.out" "$GEN/eq_r2.out" && RC_OUT_EQ=1
  [ "$RC_RC1" = "$RC_RC2" ] && RC_RC_EQ=1
  if [ "$RC_OUT_EQ" = "1" ] && [ "$RC_RC_EQ" = "1" ]; then RC_STATE=equal
  elif [ "$RC_OUT_EQ" = "0" ]; then RC_STATE=out_diff
  else RC_STATE=rc_diff
  fi
  return 0
}
equiv_row() { printf '%s%s%s%s%s%s%s%s%s%s%s%s%s\n' "$1" "$TAB" "$2" "$TAB" "$3" "$TAB" "$4" "$TAB" "$5" "$TAB" "$6" "$TAB" "$7" >> "$RESULTS/equiv.tsv"; }
equiv_entry() {
  local kind=$1 name=$2 src=$3 r1 r2 asm_eq=0 state
  EQ_TOTAL=$((EQ_TOTAL + 1))
  rm -f "$GEN/eq1.s" "$GEN/eq2.s"
  "$S1" "$src" "$GEN/eq1.s" "--mode=$EQUIV_MODE" 2> "$GEN/eq1.err"; r1=$?
  if [ "$r1" != "0" ] || [ ! -s "$GEN/eq1.s" ]; then
    if [ "$r1" = 2 ] && [ ! -e "$GEN/eq1.s" ] &&
       python3 "$ROOT/bootstrap/verify_reject.py" "$src" "$EQUIV_MODE" "$S1" "$S2"; then
      EQ_REJECTED=$((EQ_REJECTED + 1))
      equiv_row "$kind" "$name" verified_rejection 0 0 1 "$(first_line "$GEN/eq1.err")"
    else
      EQ_DIFF=$((EQ_DIFF + 1))
      equiv_row "$kind" "$name" compile_s1_fail 0 0 0 "$(first_line "$GEN/eq1.err")"
    fi
    return 0
  fi
  "$S2" "$src" "$GEN/eq2.s" "--mode=$EQUIV_MODE" 2> "$GEN/eq2.err"; r2=$?
  if [ "$r2" != "0" ] || [ ! -s "$GEN/eq2.s" ]; then
    EQ_DIFF=$((EQ_DIFF + 1))
    equiv_row "$kind" "$name" compile_s2_fail 0 0 0 "$(first_line "$GEN/eq2.err")"
    say "  FAIL [$kind] $name：stage1 接受但 stage2 拒绝（s2 rc=$r2：$(first_line "$GEN/eq2.err")）"
    return 0
  fi
  cmp -s "$GEN/eq1.s" "$GEN/eq2.s" && asm_eq=1
  behavior_cmp "$GEN/eq1.s" "$GEN/eq2.s"
  state=$RC_STATE
  if [ "$asm_eq" = "0" ] && [ "$state" = "equal" ]; then state=asm_diff; fi
  if [ "$asm_eq" = "1" ] && [ "$RC_STATE" = "equal" ]; then
    EQ_COMPARED=$((EQ_COMPARED + 1))
    equiv_row "$kind" "$name" equal "$asm_eq" "$RC_OUT_EQ" "$RC_RC_EQ" ""
    return 0
  fi
  EQ_DIFF=$((EQ_DIFF + 1))
  [ "$asm_eq" = "0" ] && EQ_ASM_DIFF=$((EQ_ASM_DIFF + 1))
  equiv_row "$kind" "$name" "$state" "$asm_eq" "$RC_OUT_EQ" "$RC_RC_EQ" "$RC_ERR"
  say "  FAIL [$kind] $name：$state asm_equal=$asm_eq out_equal=$RC_OUT_EQ rc=$RC_RC1/$RC_RC2 $RC_ERR"
  if [ "$RC_STATE" = "out_diff" ]; then
    diff "$GEN/eq_r1.out" "$GEN/eq_r2.out" 2>/dev/null | head -6 | sed 's/^/      /'
  fi
  return 0
}

# Per-case state lives in a subshell and a private directory. Only the parent
# appends rows, in the same deterministic order as the serial traversal.
EQ_PIDS=()
EQ_DIRS=()
equiv_flush() {
  local pid dir rc=0 t ok rej diff skip adiff
  for pid in "${EQ_PIDS[@]}"; do
    wait "$pid" || rc=1
  done
  [ "$rc" = 0 ] || failrun "behavior comparison worker failed"
  for dir in "${EQ_DIRS[@]}"; do
    read -r t ok rej diff skip adiff < "$dir/counts" || failrun "missing behavior comparison counts"
    [ "$t" = 1 ] && [ "$(wc -l < "$dir/equiv.tsv")" = 1 ] || failrun "missing behavior comparison row"
    cat "$dir/equiv.tsv" >> "$RESULTS/equiv.tsv" || failrun "cannot append behavior comparison"
    EQ_TOTAL=$((EQ_TOTAL + t)); EQ_COMPARED=$((EQ_COMPARED + ok))
    EQ_REJECTED=$((EQ_REJECTED + rej)); EQ_DIFF=$((EQ_DIFF + diff))
    EQ_SKIP=$((EQ_SKIP + skip)); EQ_ASM_DIFF=$((EQ_ASM_DIFF + adiff))
  done
  EQ_PIDS=(); EQ_DIRS=()
}

equiv_submit() {
  if [ "$EQ_JOBS" = 1 ]; then
    equiv_entry "$@"
    return
  fi
  local dir="$WORK/eq-$1-$2"
  mkdir -p "$dir/gen" || failrun "cannot create comparison directory"
  (
    WORK=$dir; GEN=$dir/gen; RESULTS=$dir
    EQ_TOTAL=0; EQ_COMPARED=0; EQ_REJECTED=0; EQ_DIFF=0; EQ_SKIP=0; EQ_ASM_DIFF=0
    equiv_entry "$@" || exit 1
    echo "$EQ_TOTAL $EQ_COMPARED $EQ_REJECTED $EQ_DIFF $EQ_SKIP $EQ_ASM_DIFF" > "$dir/counts"
  ) &
  EQ_PIDS+=("$!"); EQ_DIRS+=("$dir")
  if [ "${#EQ_PIDS[@]}" -ge "$EQ_JOBS" ]; then equiv_flush; fi
}

# Locate first asm diff and classify whether diffs come solely from the source path.
locate_diff() {
  python3 - "$1" "$2" "$3" "$SRC" <<'PY'
import json
import re
import sys

a_path, b_path, out_path, src = sys.argv[1:5]
NL = chr(10)
SRC_EXTS = ('.py', '.pyi', '.pysig')


def read_lines(p):
    with open(p, encoding='utf-8', errors='replace') as f:
        return f.read().split(NL)


def ascii_content(line):
    i = line.find('"')
    j = line.rfind('"')
    if i < 0 or j <= i:
        return None
    return line[i + 1:j]


def path_like(raw):
        # Match only absolute source file paths (or the compiled source arg) so ordinary
        # strings and relative literals are never masked as path-only diffs.
    if raw is None:
        return False
    if raw == src:
        return True
    if not raw.startswith('/'):
        return False
    return '/' in raw[1:] and raw.endswith(SRC_EXTS)


def mark_path_lines(lines):
        # Return {line_index: normalized_line} for source-path pool entries, .Ldbfile, and .file 1.
    marks = {}
    n = len(lines)
    i = 0
    while i < n:
        line = lines[i]
        m = re.match(r'^\.Lstr(\d+):$', line)
        if m:
            j = i + 1
            ascii_idx = -1
            while j < n and j <= i + 12:
                lj = lines[j]
                if lj.startswith('\t.ascii "'):
                    ascii_idx = j
                    break
                if lj.startswith('\t.Lstr') or lj.startswith('\t.byte 0'):
                    break
                j += 1
            if ascii_idx > 0 and path_like(ascii_content(lines[ascii_idx])):
                for k in range(i + 1, ascii_idx):
                    if re.match(r'^\t\.quad (0x[0-9a-f]+|-?\d+)$', lines[k]):
                        marks[k] = '\t.quad @STRPATH_META@'
                marks[ascii_idx] = '\t.ascii "@SRCPATH@"'
                i = ascii_idx
        else:
            m2 = re.match(r'^\t\.Ldbfile: \.asciz "(.*)"$', line)
            if m2 and path_like(m2.group(1)):
                marks[i] = '\t.Ldbfile: .asciz "@SRCPATH@"'
            else:
                m3 = re.match(r'^\t\.file 1 "(.*)"$', line)
                if m3 and path_like(m3.group(1)):
                    marks[i] = '\t.file 1 "@SRCPATH@"'
        i += 1
    return marks


def apply_marks(lines, marks):
    out = list(lines)
    for i, rep in marks.items():
        if i < len(out):
            out[i] = rep
    return out


A = read_lines(a_path)
B = read_lines(b_path)
marks_a = mark_path_lines(A)
marks_b = mark_path_lines(B)
NA = apply_marks(A, marks_a)
NB = apply_marks(B, marks_b)

n = min(len(A), len(B))
raw = [i for i in range(n) if A[i] != B[i]]
first = raw[0] if raw else (n if len(A) != len(B) else -1)

nn = min(len(NA), len(NB))
nd = [i for i in range(nn) if NA[i] != NB[i]]
length_diff = abs(len(A) - len(B))
path_only = (bool(raw) or length_diff > 0) and not nd and len(NA) == len(NB)
path_related = sum(1 for i in raw if i in marks_a and i in marks_b)


def context(lines, idx):
    section = ''
    func = ''
    for j in range(max(0, idx), -1, -1):
        s = lines[j]
        if not func and s.startswith('# ---- '):
            func = s[7:].split(' (')[0]
        if not section and s.lstrip().startswith('.section '):
            section = s.strip()
        if func and section:
            break
    return section, func


hunks = 0
prev = -10
for i in raw:
    if i - prev > 1:
        hunks += 1
    prev = i

doc = {
    'a': a_path,
    'b': b_path,
    'a_lines': len(A),
    'b_lines': len(B),
    'first_diff_line': (first + 1) if first >= 0 else 0,
    'diff_lines': len(raw) + (length_diff if first >= 0 else 0),
    'hunks': hunks,
    'path_only': path_only,
    'path_related_diff_lines': path_related,
    'non_path_diff_lines': len(nd) + (abs(len(NA) - len(NB)) if nd else 0),
    'first_nonpath_diff_line': (nd[0] + 1) if nd else 0,
    'path_marks_a': len(marks_a),
    'path_marks_b': len(marks_b),
    'section': '',
    'function': '',
    'first_diff_a': '',
    'first_diff_b': '',
}
if first >= 0:
    doc['section'], doc['function'] = context(A, first)
    doc['first_diff_a'] = (A[first][:200] if first < len(A) else '<eof>')
    doc['first_diff_b'] = (B[first][:200] if first < len(B) else '<eof>')
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(doc, f, ensure_ascii=False, indent=1)
    f.write(NL)
if first >= 0:
    print('  first-diff: line %d section=%r func=%r' % (first + 1, doc['section'], doc['function']))
    print('    a: ' + doc['first_diff_a'])
    print('    b: ' + doc['first_diff_b'])
print('  path_only=%s path_lines=%d nonpath_lines=%d path_blocks=%d/%d'
      % (path_only, doc['path_related_diff_lines'], doc['non_path_diff_lines'],
         doc['path_marks_a'], doc['path_marks_b']))
PY
}
json_summary() {
  python3 - "$RESULTS" "$JSON_PATH" "$1" <<'PY'
import json
import os
import sys
res, out_path, exit_code = sys.argv[1], sys.argv[2], int(sys.argv[3])
def read_kv(p):
    d = {}
    if not os.path.exists(p):
        return d
    with open(p, encoding='utf-8') as f:
        for line in f:
            line = line.rstrip(chr(10))
            if not line:
                continue
            parts = line.split(chr(9), 1)
            d[parts[0]] = parts[1] if len(parts) > 1 else ''
    return d
def read_table(p):
    rows = []
    if not os.path.exists(p):
        return rows
    with open(p, encoding='utf-8') as f:
        lines = [x.rstrip(chr(10)) for x in f if x.strip()]
    if not lines:
        return rows
    hdr = lines[0].split(chr(9))
    for line in lines[1:]:
        parts = line.split(chr(9))
        if len(parts) < len(hdr):
            parts = parts + [''] * (len(hdr) - len(parts))
        rows.append(dict(zip(hdr, parts)))
    return rows
kv = read_kv(os.path.join(res, 'kv.tsv'))
doc = {}
bool_suffix = ('_ok', '_equal', '_deterministic', '_ready', '_verified', '_present', '_path_only', '_only')
for key, val in kv.items():
    node = doc
    parts = key.split('.')
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    leaf = parts[-1]
    if val in ('0', '1') and leaf.endswith(bool_suffix):
        node[leaf] = val == '1'
    else:
        try:
            node[leaf] = int(val)
        except ValueError:
            node[leaf] = val
doc['exit_code'] = exit_code
for name, fn in (('probes', 'probes.tsv'), ('fixedpoint', 'fixedpoint.tsv'),
                  ('corpus', 'corpus.tsv'), ('equiv', 'equiv.tsv'), ('selftest', 'selftest.tsv')):
    rows = read_table(os.path.join(res, fn))
    if rows:
        doc.setdefault('tables', {})[name] = rows
diff_path = os.path.join(res, 'diff.json')
if os.path.exists(diff_path):
    with open(diff_path, encoding='utf-8') as f:
        doc['diff'] = json.load(f)
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(doc, f, ensure_ascii=False, indent=1)
    f.write(chr(10))
print('json: ' + out_path)
verdict = doc.get('verdict', {})
if verdict:
    print('verdict: ' + str(verdict))
PY
}

# --selftest: verify harness checks only (does not produce fixed-point evidence).
run_selftest() {
  local st=$WORK/selftest fails=0
  mkdir -p "$st"
  local probe=$ROOT/tests/compiler/asm_cases/while_sum.py
  [ -f "$probe" ] || probe=$SMOKE_CASE
  say "[selftest] harness 机制自检（不产生 fixed-point 证据）"
  say "  probe: $probe"
  printf 'id%sstate%sevidence\n' "$TAB" "$TAB" > "$RESULTS/selftest.tsv"
  selftest_row() { printf '%s%s%s%s%s\n' "$1" "$TAB" "$2" "$TAB" "$3" >> "$RESULTS/selftest.tsv"; }

    # T1: two emissions from the same binary with isolated caches match byte-for-byte.
  rm -rf "$WORK/cache/st-a" "$WORK/cache/st-b"
  PYADAMAS_CACHE_DIR=$WORK/cache/st-a stage0_run asm -O2 "$probe" > "$st/a.s" 2> "$st/a.err"
  local rc_a=$?
  PYADAMAS_CACHE_DIR=$WORK/cache/st-b stage0_run asm -O2 "$probe" > "$st/b.s" 2> "$st/b.err"
  local rc_b=$?
  if [ "$rc_a" = "0" ] && [ "$rc_b" = "0" ] && cmp -s "$st/a.s" "$st/b.s"; then
    selftest_row T1_asm_deterministic pass "asm=$(wc -l < "$st/a.s")L"
  else
    selftest_row T1_asm_deterministic FAIL "rc=$rc_a/$rc_b"
    fails=$((fails + 1))
  fi

    # T2: fixed-path assemble+link produces byte-identical binaries twice.
  if assemble_and_link "$st/a.s" "$st/b1.bin"; then
    as_sha1=$("$st/b1.bin" > /dev/null 2>&1; sha_of "$st/b1.bin")
    if assemble_and_link "$st/a.s" "$st/b2.bin"; then
      if [ "$as_sha1" = "$(sha_of "$st/b2.bin")" ]; then
        selftest_row T2_link_deterministic pass "bin=$(sha_of "$st/b1.bin" | cut -c1-16)"
      else
        selftest_row T2_link_deterministic FAIL "same .s -> different binaries"
        fails=$((fails + 1))
      fi
    else
      selftest_row T2_link_deterministic FAIL "link failed (cc=$(first_line "$GEN/cc.err"))"
      fails=$((fails + 1))
    fi
  else
    selftest_row T2_link_deterministic FAIL "assemble/link failed (as=$(first_line "$GEN/as.err"))"
    fails=$((fails + 1))
  fi

    # T3: diff locator reports an injected line-30 difference.
  local total_lines
  total_lines=$(wc -l < "$st/a.s")
  if [ "$total_lines" -ge 40 ]; then
    awk -v n=30 'NR==n {print "# SELFTEST-INJECTED-DIFF"; next} {print}' "$st/a.s" > "$st/mut.s"
    locate_diff "$st/a.s" "$st/mut.s" "$st/diff.json" > /dev/null 2>&1 || true
    local got_line got_lines got_hunks
    got_line=$(grep -m1 '"first_diff_line"' "$st/diff.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    got_lines=$(grep -m1 '"diff_lines"' "$st/diff.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    got_hunks=$(grep -m1 '"hunks"' "$st/diff.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    if [ "$got_line" = "30" ] && [ "$got_lines" = "1" ] && [ "$got_hunks" = "1" ]; then
      selftest_row T3_diff_locator pass "line=30 hunks=1"
    else
      selftest_row T3_diff_locator FAIL "line=$got_line lines=$got_lines hunks=$got_hunks"
      fails=$((fails + 1))
    fi
  else
    selftest_row T3_diff_locator FAIL "probe asm too short ($total_lines lines)"
    fails=$((fails + 1))
  fi

    # T4: state classifier.
  local s_ok s_block s_broken1 s_broken2
  s_ok=$(classify_state 0 "$st/a.s")
  s_block=$(classify_state 2 "$st/does-not-exist.s")
  s_broken1=$(classify_state 1 "$st/a.s")
  : > "$st/empty.s"
  s_broken2=$(classify_state 0 "$st/empty.s")
  if [ "$s_ok" = "accepted" ] && [ "$s_block" = "blocked" ] && [ "$s_broken1" = "broken" ] && [ "$s_broken2" = "broken" ]; then
    selftest_row T4_state_machine pass "accepted/blocked/broken"
  else
    selftest_row T4_state_machine FAIL "$s_ok/$s_block/$s_broken1/$s_broken2"
    fails=$((fails + 1))
  fi

    # T5: fixed-point comparison accept/reject paths.
  cp "$st/a.s" "$st/p1.s"
  cp "$st/a.s" "$st/p2.s"
  if cmp -s "$st/p1.s" "$st/p2.s"; then
    if cmp -s "$st/p1.s" "$st/mut.s"; then
      selftest_row T5_fixedpoint_compare FAIL "mutated file compared equal"
      fails=$((fails + 1))
    else
      selftest_row T5_fixedpoint_compare pass "equal->equal, mutated->differ"
    fi
  else
    selftest_row T5_fixedpoint_compare FAIL "identical copies compared differ"
    fails=$((fails + 1))
  fi

    # T6: identical source at a different absolute path yields path_only=true.
  local alt_dir=$st/alt_path_dir
  mkdir -p "$alt_dir"
  cp "$probe" "$alt_dir/probe.py"
  PYADAMAS_CACHE_DIR=$WORK/cache/st-alt stage0_run asm -O2 "$alt_dir/probe.py" > "$st/alt.s" 2> "$st/alt.err"
  local rc_alt=$?
  local alt_diff=-1 alt_only=false alt_nonpath=-1
  if [ "$rc_alt" = "0" ]; then
    locate_diff "$st/a.s" "$st/alt.s" "$st/diff_alt.json" > /dev/null 2>&1 || true
    alt_diff=$(grep -m1 '"diff_lines"' "$st/diff_alt.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    alt_nonpath=$(grep -m1 '"non_path_diff_lines"' "$st/diff_alt.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    grep -q '"path_only": true' "$st/diff_alt.json" 2>/dev/null && alt_only=true
  fi
  if [ "$rc_alt" = "0" ] && [ "$alt_diff" -ge 5 ] && [ "$alt_only" = "true" ] && [ "$alt_nonpath" = "0" ]; then
    selftest_row T6_path_contract pass "same content @2 paths: diff=$alt_diff positions, path_only=true"
  else
    selftest_row T6_path_contract FAIL "rc=$rc_alt diff=$alt_diff path_only=$alt_only non_path=$alt_nonpath"
    fails=$((fails + 1))
  fi

    # T7: adding a non-path diff must yield path_only=false.
  local mix_diff=-1 mix_only=false mix_nonpath=-1
  if [ -s "$st/alt.s" ]; then
    awk 'NR==3 {print "# SELFTEST-MUTATED-LINE"; next} {print}' "$st/alt.s" > "$st/alt_mut.s"
    locate_diff "$st/a.s" "$st/alt_mut.s" "$st/diff_mix.json" > /dev/null 2>&1 || true
    mix_diff=$(grep -m1 '"diff_lines"' "$st/diff_mix.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    mix_nonpath=$(grep -m1 '"non_path_diff_lines"' "$st/diff_mix.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    grep -q '"path_only": true' "$st/diff_mix.json" 2>/dev/null && mix_only=true
  fi
  if [ "$mix_only" = "false" ] && [ "$mix_nonpath" -ge 1 ]; then
    selftest_row T7_path_only_safe pass "path diff + 1 real diff: path_only=false non_path=$mix_nonpath"
  else
    selftest_row T7_path_only_safe FAIL "diff=$mix_diff path_only=$mix_only non_path=$mix_nonpath（真差异被路径归一化掩盖？）"
    fails=$((fails + 1))
  fi

  meta selftest_checks 7
  meta selftest_fail "$fails"
  meta selftest_pass "$([ "$fails" = "0" ] && echo 1 || echo 0)"
  meta verdict.value "$([ "$fails" = "0" ] && echo selftest_pass || echo selftest_fail)"
  say ""
  if [ "$fails" = "0" ]; then
    say "[selftest] 7/7 pass —— harness 机制可运行（asm 确定性 / 固定路径链接 / 差异定位 / 状态机 / 比较路径 / 路径契约 / 分类器安全）"
    json_summary 0
    exit 0
  fi
  say "[selftest] $fails/7 FAIL"
  json_summary 1
  exit 1
}

if [ "$SELFTEST" = "1" ]; then
  run_selftest
fi

# [1/8] Splice compiler sources in manifest order.
say "[1/8] amalgamate compiler source -> $SRC"
STAGE_T0=$(now_ns)
printf 'file%slines%sbytes%ssha256\n' "$TAB" "$TAB" "$TAB" > "$RESULTS/amalgam.tsv"
add_src_row() {
  local p=$1 lines bytes
  lines=$(wc -l < "$p")
  bytes=$(wc -c < "$p")
  printf '%s%s%s%s%s%s%s\n' "$p" "$TAB" "$lines" "$TAB" "$bytes" "$TAB" "$(sha_of "$p")" >> "$RESULTS/amalgam.tsv"
}
cut_tail_main() {
  local f=$1 ln
  ln=$(grep -n '^def main() -> int:$' "$f" | head -1 | cut -d: -f1)
  if [ -n "$ln" ]; then head -n $((ln - 1)) "$f"; else cat "$f"; fi
}
if [ -n "$AMALGAM" ]; then
  [ -f "$AMALGAM" ] || die "--amalgam not found: $AMALGAM"
  cp "$AMALGAM" "$SRC" || failrun "cannot copy amalgam: $AMALGAM"
  add_src_row "$AMALGAM"
  meta amalgam.prebuilt 1
  meta amalgam.source_path "$AMALGAM"
else
    # Single source of truth for splice order (explicit file list, no globs).
  MAN_EXTRA=()
  for e in "${EXTRA_SRCS[@]:-}"; do [ -n "$e" ] && MAN_EXTRA+=(--extra-src "$e"); done
  python3 "$ROOT/tools/selfhost_manifest.py" --emit compiler \
      ${MAN_EXTRA[@]+"${MAN_EXTRA[@]}"} > "$SRC" || failrun "amalgamation failed"
  for g in parser asm lower ir opt pc; do
    while IFS= read -r rel; do add_src_row "$ROOT/$rel"; done < <(python3 "$ROOT/tools/selfhost_manifest.py" --group "$g")
  done
  for e in "${EXTRA_SRCS[@]:-}"; do [ -n "$e" ] && add_src_row "$e"; done
  meta amalgam.prebuilt 0
fi
cp "$ROOT/bootstrap/_pa_jobs.cpya" "$AMALG_DIR/_pa_jobs.cpya" || failrun "cannot stage process declarations"
JOBS_ABI_SHA=$(sha_of "$ROOT/bootstrap/_pa_jobs.cpya")
AMALG_LINES=$(wc -l < "$SRC")
AMALG_BYTES=$(wc -c < "$SRC")
AMALG_SHA=$(sha_of "$SRC")
meta amalgam.lines "$AMALG_LINES"
meta amalgam.bytes "$AMALG_BYTES"
meta amalgam.sha256 "$AMALG_SHA"
meta amalgam.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
# Ensure the amalgam source content does not change between generations.
SRC_REAL=$(readlink -f "$SRC" 2>/dev/null || echo "$SRC")
amalgam_guard() {
  local now
  now=$(sha_of "$SRC")
  [ "$(sha_of "$AMALG_DIR/_pa_jobs.cpya")" = "$JOBS_ABI_SHA" ] || failrun "process declarations changed"
  if [ "$now" != "$AMALG_SHA" ]; then
    failrun "源路径契约破坏：amalgam 内容在 $1 期间改变（$AMALG_SHA -> $now）：P1/P2 不再可比"
  fi
}
# Reuse cached verified verdicts only; never read cache during --inject-diff.
FP_CACHE_FILE=
if [ "$STANDALONE" = 1 ]; then
  STANDALONE_FP=$(python3 "$ROOT/tools/selfhost_standalone.py" --fingerprint) || failrun "standalone fingerprint failed"
  [ -n "$STANDALONE_FP" ] || failrun "empty standalone fingerprint"
  meta standalone.fingerprint "$STANDALONE_FP"
fi
if [ -n "$CACHE_DIR" ] && [ -z "$INJECT_DIFF" ]; then
  FP_FP=$(fixedpoint_fingerprint)
  FP_CACHE_FILE=$CACHE_DIR/verdict-$FP_FP.json
  meta fixedpoint_cache.fingerprint "$FP_FP"
  meta fixedpoint_cache.file "$FP_CACHE_FILE"
  if [ -s "$FP_CACHE_FILE" ]; then
    if python3 - "$FP_CACHE_FILE" "$FP_FP" <<'PY'
import json
import sys
try:
    doc = json.load(open(sys.argv[1], encoding='utf-8'))
except Exception:
    sys.exit(1)
verdict = doc.get('verdict') or {}
cache = doc.get('fixedpoint_cache') or {}
sys.exit(0 if verdict.get('result') == 'verified' and cache.get('fingerprint') == sys.argv[2] else 1)
PY
    then
      cp "$FP_CACHE_FILE" "$JSON_PATH" || die "cannot write cache-hit json: $JSON_PATH"
      meta cache.hit 1
      say ""
      say "cache hit：指纹 ${FP_FP:0:16}...（stage0/rt.o/L5/mode/链接工具链/等价套件参数均未变）"
      python3 - "$JSON_PATH" <<'PY'
import json
import sys
d = json.load(open(sys.argv[1], encoding='utf-8'))
d["cache"]["hit"] = 1
with open(sys.argv[1], "w", encoding="utf-8") as cached_copy:
    json.dump(d, cached_copy, indent=2)
    cached_copy.write("\n")
v = d.get('verdict') or {}
fp = d.get('fixedpoint') or {}
s1 = d.get('s1_build') or {}
s2 = d.get('s2_build') or {}
eq = d.get('equiv') or {}
print('  verified_at : ' + str(d.get('started_at', '?')))
print('  stage1 sha  : ' + str(s1.get('sha256', '?'))[:16] + '...   stage2: ' + str(s2.get('sha256', '?'))[:16] + '...')
print('  P1==P2      : ' + str(fp.get('p1_p2_equal')) + '    stage2==stage3: ' + str(fp.get('binaries_equal')))
if eq:
    print('  equiv       : total=%s compared=%s diff=%s skip=%s' % (eq.get('total'), eq.get('compared'), eq.get('diff'), eq.get('skip')))
PY
      say "RESULT: OK（stage2 fixed-point verified，cache hit；--no-cache 强制重跑）"
      exit 0
    fi
  fi
fi
say ""
# [2/8] Build gen-1 compiler and verify cold rebuild determinism when requested.
say "[2/8] stage1 = stage0 build $OLEVEL <amalgam>"
STAGE_T0=$(now_ns)
S1=$BIN_DIR/stage1
rm -rf "$CACHE0" && mkdir -p "$CACHE0" || failrun "cannot reset stage0 cache"
B0=$(now_ns)
PYADAMAS_PARALLEL_PARSE=1 PYADAMAS_PARALLEL_LOWER=1 PYADAMAS_CODEGEN_JOBS="$CODEGEN_JOBS" PYADAMAS_CODEGEN_TRACE=1 PYADAMAS_GC_THRESHOLD_MB="$SELF_GC_MB" PYADAMAS_CACHE_DIR="$CACHE0" stage0_run build "$OLEVEL" -o "$BIN_DIR/stage1" "$SRC" 2> "$WORK/s1_build.err" || {
  head -20 "$WORK/s1_build.err" >&2
  failrun "stage0 build of amalgamated compiler failed"
}
B1=$(now_ns)
record_workers s1_build "$WORK/s1_build.err"
record_assembler s1_build "$WORK/s1_build.err"
S1_BYTES=$(wc -c < "$BIN_DIR/stage1")
S1_SHA=$(sha_of "$BIN_DIR/stage1")
say "      stage1: ${S1_BYTES}B sha256=${S1_SHA:0:16}... build=$(( (B1 - B0) / 1000000 ))ms"
if [ "$FIXEDPOINT" = "1" ]; then
    # Skip cold rebuild in lightweight gate mode.
  S1_REBUILD_SHA=; S1_DET=-1
  say "      rebuild: skipped（--fixedpoint 轻量：确定性复跑见完整模式/T5）"
else
    # Cold rebuild at the same path must produce byte-identical output.
  rm -rf "$CACHE0" && mkdir -p "$CACHE0" || failrun "cannot reset stage0 cache"
  B2=$(now_ns)
  PYADAMAS_PARALLEL_PARSE=1 PYADAMAS_PARALLEL_LOWER=1 PYADAMAS_CODEGEN_JOBS="$CODEGEN_JOBS" PYADAMAS_CODEGEN_TRACE=1 PYADAMAS_GC_THRESHOLD_MB="$SELF_GC_MB" PYADAMAS_CACHE_DIR="$CACHE0" stage0_run build "$OLEVEL" -o "$BIN_DIR/stage1" "$SRC" 2> "$WORK/s1_rebuild.err" || failrun "stage0 rebuild failed"
  B3=$(now_ns)
  S1_REBUILD_SHA=$(sha_of "$BIN_DIR/stage1")
  S1_DET=0
  [ "$S1_SHA" = "$S1_REBUILD_SHA" ] && S1_DET=1
  say "      rebuild: $(( (B3 - B2) / 1000000 ))ms deterministic=$S1_DET"
  if [ "$S1_DET" = "0" ]; then
    failrun "stage0 构建不可复现：同路径冷重建二进制不同（$S1_SHA vs $S1_REBUILD_SHA）"
  fi
fi
meta s1_build.ok 1
meta s1_build.bytes "$S1_BYTES"
meta s1_build.sha256 "$S1_SHA"
meta s1_build.ms "$(( (B1 - B0) / 1000000 ))"
meta s1_build.deterministic "$S1_DET"
if [ "$STANDALONE" = 1 ]; then
  say "      stage1: standalone + native -O2（不调用 stage0 参考或回退）"
  python3 "$ROOT/tools/selfhost_standalone.py" --seed "$S1" --rt-o "$RT_O" --jobs "${CHECKALL_GUARD_JOBS:-6}" --json "$WORK/standalone.json" &
  GUARD_PID=$!
fi
say ""

# [3/8] Smoke-test gen-1 compiler.
say "[3/8] stage1 smoke: compile+link+run $SMOKE_CASE"
STAGE_T0=$(now_ns)
SMOKE_MODE="$MODE"
SMOKE_MODE_FLAG=1
"$S1" "$SMOKE_CASE" "$GEN/s1_smoke.s" "--mode=$MODE" 2> "$WORK/s1_smoke.err"
SMOKE_RC=$?
SMOKE_STATE=$(classify_state "$SMOKE_RC" "$GEN/s1_smoke.s")
if [ "$SMOKE_STATE" != "accepted" ]; then
    # Fall back to native mode if the smoke case is rejected under the selected mode.
  "$S1" "$SMOKE_CASE" "$GEN/s1_smoke.s" 2> "$WORK/s1_smoke.err"
  SMOKE_RC=$?
  SMOKE_STATE=$(classify_state "$SMOKE_RC" "$GEN/s1_smoke.s")
  SMOKE_MODE=native
  SMOKE_MODE_FLAG=0
fi
if [ "$SMOKE_STATE" != "accepted" ]; then
  failrun "stage1 smoke: state=$SMOKE_STATE rc=$SMOKE_RC err=$(first_line "$WORK/s1_smoke.err")"
fi
assemble_and_link "$GEN/s1_smoke.s" "$GEN/s1_smoke.bin" || failrun "stage1 smoke link failed (as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err"))"
"$GEN/s1_smoke.bin" > "$WORK/s1_smoke.out" 2> "$WORK/s1_smoke.run.err"
SMOKE_RUN_RC=$?
python3 "$SMOKE_CASE" > "$WORK/s1_smoke.ref" 2>/dev/null
SMOKE_REF_RC=$?
SMOKE_OUT_OK=0
if [ "$SMOKE_RUN_RC" = "$SMOKE_REF_RC" ] && cmp -s "$WORK/s1_smoke.out" "$WORK/s1_smoke.ref"; then SMOKE_OUT_OK=1; fi
say "      mode=$SMOKE_MODE asm=$(wc -l < "$GEN/s1_smoke.s")L stdout_ok=$SMOKE_OUT_OK rc=$SMOKE_RUN_RC"
if [ "$SMOKE_OUT_OK" != "1" ]; then
  failrun "stage1 smoke: stdout/rc 与 CPython 不一致（stage1 二进制不可用）"
fi
meta s1_smoke.ok 1
meta s1_smoke.mode "$SMOKE_MODE"
meta s1_smoke.rc "$SMOKE_RUN_RC"
meta s1_smoke.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
say ""

# [3.5/8] Source-path contract probe (same-path determinism and path-only alt-path diff).
say "[3.5/8] path contract probe（同内容异路径 → 仅路径行差异；P1/P2 必须同绝对路径）"
STAGE_T0=$(now_ns)
PROBE_PATH_DIR=$WORK/pathprobe
mkdir -p "$PROBE_PATH_DIR" || failrun "cannot create path probe dir"
PROBE_ALT=$PROBE_PATH_DIR/$(basename "$SMOKE_CASE")
cp "$SMOKE_CASE" "$PROBE_ALT" || failrun "cannot copy smoke case to alt path"
smoke_emit() {
  if [ "$SMOKE_MODE_FLAG" = "1" ]; then
    "$S1" "$1" "$2" "--mode=$SMOKE_MODE" 2> "$GEN/pathprobe.err"
  else
    "$S1" "$1" "$2" 2> "$GEN/pathprobe.err"
  fi
}
# Same path twice must be byte-identical.
smoke_emit "$SMOKE_CASE" "$GEN/path_same.s"
PC_SAME_RC=$?
PC_SAME_EQ=0
if [ "$PC_SAME_RC" = "0" ] && cmp -s "$GEN/s1_smoke.s" "$GEN/path_same.s"; then PC_SAME_EQ=1; fi
if [ "$PC_SAME_EQ" != "1" ]; then
  failrun "path contract: 同路径两次发射不同（rc=$PC_SAME_RC）—— 连不确定性下限都不满足"
fi
# Same content at a different path must differ only on path lines.
smoke_emit "$PROBE_ALT" "$GEN/path_alt.s"
PC_ALT_RC=$?
PC_ALT_DIFF=0; PC_ALT_ONLY=0; PC_ALT_NONPATH=0; PC_ALT_MARKS=0
if [ "$PC_ALT_RC" = "0" ] && [ -s "$GEN/path_alt.s" ]; then
  locate_diff "$GEN/s1_smoke.s" "$GEN/path_alt.s" "$RESULTS/path_contract.json" > "$WORK/path_probe.log" 2>&1 || true
  if [ -f "$RESULTS/path_contract.json" ]; then
    PC_ALT_DIFF=$(grep -m1 '"diff_lines"' "$RESULTS/path_contract.json" | cut -d: -f2 | tr -d ' ,')
    PC_ALT_NONPATH=$(grep -m1 '"non_path_diff_lines"' "$RESULTS/path_contract.json" | cut -d: -f2 | tr -d ' ,')
    PC_ALT_MARKS=$(grep -m1 '"path_marks_a"' "$RESULTS/path_contract.json" | cut -d: -f2 | tr -d ' ,')
    grep -q '"path_only": true' "$RESULTS/path_contract.json" && PC_ALT_ONLY=1
  fi
fi
PC_PREMISE=0
if [ "$PC_ALT_ONLY" = "1" ] && [ "$PC_ALT_NONPATH" = "0" ] && [ "$PC_ALT_DIFF" -ge 5 ]; then PC_PREMISE=1; fi
SMOKE_REAL=$(readlink -f "$SMOKE_CASE" 2>/dev/null || echo "$SMOKE_CASE")
PC_LITERALS=$(grep -Fc "$SMOKE_REAL" "$GEN/s1_smoke.s" 2>/dev/null || true)
[ -n "$PC_LITERALS" ] || PC_LITERALS=0
say "      same-path emit equal=$PC_SAME_EQ ; alt-path diff=$PC_ALT_DIFF lines path_only=$PC_ALT_ONLY non_path=$PC_ALT_NONPATH ; smoke path literals=$PC_LITERALS"
if [ "$PC_PREMISE" != "1" ]; then
  say "      WARN: 异路径差异不是「纯路径行」（path_only=$PC_ALT_ONLY non_path=$PC_ALT_NONPATH）：路径可能影响其它产物位，需复查"
fi
meta path_contract.mode "same-absolute-path"
meta path_contract.src_path "$SRC"
meta path_contract.src_realpath "$SRC_REAL"
meta path_contract.src_sha256 "$AMALG_SHA"
meta path_contract.cross_run_requires_fixed_work "$([ "$WORK_GIVEN" = "1" ] && echo 0 || echo 1)"
meta path_contract.smoke_path_literals "$PC_LITERALS"
meta path_contract.same_path_emit_equal "$PC_SAME_EQ"
meta path_contract.alt_path "$PROBE_ALT"
meta path_contract.alt_diff_lines "$PC_ALT_DIFF"
meta path_contract.alt_path_only "$PC_ALT_ONLY"
meta path_contract.alt_non_path_lines "$PC_ALT_NONPATH"
meta path_contract.alt_path_blocks "$PC_ALT_MARKS"
meta path_contract.premise_ok "$PC_PREMISE"
meta path_contract.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
say ""

# [4/8] Emit gen-1 compiler asm.
say "[4/8] stage1 self-apply (mode=$MODE) -> P1"
printf '%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s\n' "id" "$TAB" "target" "$TAB" "mode" "$TAB" "rc" "$TAB" "asm_bytes" "$TAB" "deterministic" "$TAB" "state" "$TAB" "emit_ms" "$TAB" "first_error" > "$RESULTS/probes.tsv"
PROBE_RC=0; PROBE_STATE=broken; PROBE_ERR=; PROBE_BYTES=0; PROBE_DET=0
probe_emit() {
  local id=$1 md=$2 out=$3 t0 t1 rc bytes det=0 state err
  rm -f "$out" "$out.b"
  t0=$(now_ns)
  PYADAMAS_PARALLEL_PARSE=1 PYADAMAS_PARALLEL_LOWER=1 PYADAMAS_CODEGEN_JOBS="$CODEGEN_JOBS" PYADAMAS_CODEGEN_TRACE=1 PYADAMAS_GC_THRESHOLD_MB="$SELF_GC_MB" "$S1" "$SRC" "$out" "--mode=$md" 2> "$WORK/probe.err"
  rc=$?
  t1=$(now_ns)
  state=$(classify_state "$rc" "$out")
  bytes=0; [ -f "$out" ] && bytes=$(wc -c < "$out")
  err=; [ "$state" != "accepted" ] && err=$(first_line "$WORK/probe.err")
  if [ "$state" = "accepted" ] && [ "$FIXEDPOINT" = "0" ]; then
    PYADAMAS_PARALLEL_PARSE=1 PYADAMAS_PARALLEL_LOWER=1 PYADAMAS_CODEGEN_JOBS="$CODEGEN_JOBS" PYADAMAS_CODEGEN_TRACE=1 PYADAMAS_GC_THRESHOLD_MB="$SELF_GC_MB" "$S1" "$SRC" "$out.b" "--mode=$md" 2>/dev/null
    cmp -s "$out" "$out.b" && det=1
    rm -f "$out.b"
  fi
  printf '%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s\n' "$id" "$TAB" "$SRC" "$TAB" "$md" "$TAB" "$rc" "$TAB" "$bytes" "$TAB" "$det" "$TAB" "$state" "$TAB" "$(( (t1 - t0) / 1000000 ))" "$TAB" "$err" >> "$RESULTS/probes.tsv"
  PROBE_RC=$rc; PROBE_STATE=$state; PROBE_ERR=$err; PROBE_BYTES=$bytes; PROBE_DET=$det
}
P1=$GEN/P1.s
NOT_READY=0
STAGE_T0=$(now_ns)
amalgam_guard "[4/8] P1 前"
probe_emit "self:$MODE" "$MODE" "$P1"
P1_RC=$PROBE_RC; P1_STATE=$PROBE_STATE; P1_ERR=$PROBE_ERR; P1_BYTES=$PROBE_BYTES; P1_DET=$PROBE_DET
amalgam_guard "[4/8] P1 后"
meta s1_selfapply.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
if [ "$P1_STATE" = accepted ]; then record_workers s1_selfapply "$WORK/probe.err"; fi
[ "$FIXEDPOINT" = "1" ] && [ "$P1_STATE" = "accepted" ] && P1_DET=-1
say "      self:$MODE rc=$P1_RC state=$P1_STATE asm_bytes=$P1_BYTES deterministic=$P1_DET"
if [ "$P1_ERR" != "" ]; then say "      first error: $P1_ERR"; fi
if [ "$P1_STATE" = "broken" ]; then
  failrun "stage1 self-apply 状态不自洽（rc=$P1_RC asm_bytes=$P1_BYTES）：既非成功产出也非 fail-closed"
fi
if [ "$P1_STATE" = "accepted" ] && [ "$P1_DET" != "1" ] && [ "$FIXEDPOINT" = "0" ]; then
  failrun "stage1 自编译产物不确定：同一输入两次发射 asm 不同（fixed-point 前置失败）"
fi
if [ "$P1_STATE" = "accepted" ]; then
    # Expected source-path literal count: 3 (.Lstr ascii, .Ldbfile, .file).
  P1_LITERALS=$(grep -Fc "$SRC_REAL" "$P1" 2>/dev/null || true)
  [ -n "$P1_LITERALS" ] || P1_LITERALS=0
  meta path_contract.p1_path_literals "$P1_LITERALS"
fi
if [ "$P1_STATE" = "blocked" ]; then
  NOT_READY=1
  say "      => BLOCKED：stage1 拒绝编译自身（rc=2、0 字节产物 = fail-closed）；stage2 不可达"
    # Probe other modes for diagnostics only.
  for md in native canonical auto; do
    [ "$md" = "$MODE" ] && continue
    probe_emit "self:$md" "$md" "$GEN/probe_$md.s"
    say "      self:$md rc=$PROBE_RC state=$PROBE_STATE bytes=$PROBE_BYTES <- $PROBE_ERR"
  done
fi
meta s1_selfapply.mode "$MODE"
meta s1_selfapply.rc "$P1_RC"
meta s1_selfapply.asm_bytes "$P1_BYTES"
meta s1_selfapply.deterministic "$P1_DET"
meta s1_selfapply.state "$P1_STATE"
meta s1_selfapply.first_error "$P1_ERR"
meta readiness.ready "$([ "$NOT_READY" = "0" ] && echo 1 || echo 0)"
meta readiness.blocker "$P1_ERR"
say ""
# [5/8] Build and smoke-test gen-2 compiler.
S2=$BIN_DIR/stage2
P2=$GEN/P2.s
STAGE3=$BIN_DIR/stage3
BIN_EQ=0; FP_EQ=0; CORPUS_DIFF=0; CORPUS_TOTAL=0; CORPUS_COMPARED=0; CORPUS_RUN_DIFF=0
if [ "$NOT_READY" = "0" ]; then
  say "[5/8] stage2 = as+cc(P1 + rt.o)"
  STAGE_T0=$(now_ns)
  assemble_and_link "$P1" "$S2" compiler || failrun "stage2 link failed (as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err"))"
  record_assembler s2_build "$GEN/as.err"
  S2_BYTES=$(wc -c < "$S2")
  S2_SHA=$(sha_of "$S2")
  "$S2" 2> "$WORK/s2_usage.err" > /dev/null
  S2_USAGE_RC=$?
  say "      stage2: ${S2_BYTES}B sha256=${S2_SHA:0:16}... no-arg-rc=$S2_USAGE_RC"
  meta s2_build.ok 1
  meta s2_build.bytes "$S2_BYTES"
  meta s2_build.sha256 "$S2_SHA"
  meta s2_build.usage_rc "$S2_USAGE_RC"
  meta s2_build.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
    # Smoke-case asm emitted by gen-2 must match gen-1 byte-for-byte.
  if [ "$SMOKE_MODE" = "$MODE" ]; then
    "$S2" "$SMOKE_CASE" "$GEN/s2_smoke.s" "--mode=$MODE" 2> "$WORK/s2_smoke.err"
  else
    "$S2" "$SMOKE_CASE" "$GEN/s2_smoke.s" 2> "$WORK/s2_smoke.err"
  fi
  S2_SMOKE_RC=$?
  S2_SMOKE_STATE=$(classify_state "$S2_SMOKE_RC" "$GEN/s2_smoke.s")
  S2_SMOKE_OK=0
  if [ "$S2_SMOKE_STATE" = "accepted" ] && cmp -s "$GEN/s1_smoke.s" "$GEN/s2_smoke.s"; then S2_SMOKE_OK=1; fi
  say "      stage2 smoke: state=$S2_SMOKE_STATE asm_equal_s1=$S2_SMOKE_OK"
  meta s2_smoke.ok "$S2_SMOKE_OK"
  meta s2_smoke.state "$S2_SMOKE_STATE"
  if [ "$S2_SMOKE_OK" != "1" ]; then
    if [ "$S2_SMOKE_STATE" = "accepted" ]; then
      locate_diff "$GEN/s1_smoke.s" "$GEN/s2_smoke.s" "$RESULTS/diff_smoke.json" || true
    fi
    failrun "stage2 冒烟失败：第二代编译器的产出于 stage1 不一致（先于 fixed-point 的更强失败）"
  fi
  say ""
  # [6/8] Emit gen-2 compiler asm.
  say "[6/8] stage2 self-apply (mode=$MODE) -> P2"
  STAGE_T0=$(now_ns)
  amalgam_guard "[6/8] P2 前"
  PYADAMAS_PARALLEL_PARSE=1 PYADAMAS_PARALLEL_LOWER=1 PYADAMAS_CODEGEN_JOBS="$CODEGEN_JOBS" PYADAMAS_CODEGEN_TRACE=1 PYADAMAS_GC_THRESHOLD_MB="$SELF_GC_MB" "$S2" "$SRC" "$P2" "--mode=$MODE" 2> "$WORK/p2.err"
  P2_RC=$?
  P2_STATE=$(classify_state "$P2_RC" "$P2")
  P2_BYTES=0; [ -f "$P2" ] && P2_BYTES=$(wc -c < "$P2")
  P2_ERR=; [ "$P2_STATE" != "accepted" ] && P2_ERR=$(first_line "$WORK/p2.err")
  P2_DET=0
  if [ "$P2_STATE" = "accepted" ] && [ "$FIXEDPOINT" = "0" ]; then
    PYADAMAS_PARALLEL_PARSE=1 PYADAMAS_PARALLEL_LOWER=1 PYADAMAS_CODEGEN_JOBS="$CODEGEN_JOBS" PYADAMAS_CODEGEN_TRACE=1 PYADAMAS_GC_THRESHOLD_MB="$SELF_GC_MB" "$S2" "$SRC" "$GEN/P2b.s" "--mode=$MODE" 2>/dev/null
    cmp -s "$P2" "$GEN/P2b.s" && P2_DET=1
  fi
  [ "$FIXEDPOINT" = "1" ] && [ "$P2_STATE" = "accepted" ] && P2_DET=-1
  amalgam_guard "[6/8] P2 后"
  if [ "$P2_STATE" = "accepted" ]; then
    P2_LITERALS=$(grep -Fc "$SRC_REAL" "$P2" 2>/dev/null || true)
    [ -n "$P2_LITERALS" ] || P2_LITERALS=0
    meta path_contract.p2_path_literals "$P2_LITERALS"
  fi
  say "      self:$MODE rc=$P2_RC state=$P2_STATE asm_bytes=$P2_BYTES deterministic=$P2_DET"
  if [ "$P2_ERR" != "" ]; then say "      first error: $P2_ERR"; fi
  meta s2_selfapply.mode "$MODE"
  meta s2_selfapply.rc "$P2_RC"
  meta s2_selfapply.asm_bytes "$P2_BYTES"
  meta s2_selfapply.deterministic "$P2_DET"
  meta s2_selfapply.state "$P2_STATE"
  meta s2_selfapply.first_error "$P2_ERR"
  meta s2_selfapply.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
  if [ "$P2_STATE" = accepted ]; then record_workers s2_selfapply "$WORK/p2.err"; fi
  if [ "$P2_STATE" != "accepted" ]; then
    failrun "stage2 自编译失败（state=$P2_STATE rc=$P2_RC）：stage1 产物链接出的编译器无法编译编译器源码"
  fi
  say ""
  # [7/8] Compare gen-1 vs gen-2 asm, and gen-2 vs gen-3 linked binaries.
  say "[7/8] fixed point: P1 vs P2 (asm, byte-identical)"
    # Embedded .file 1 source paths must match byte-for-byte.
  P1_EMB_SRC=$(grep -m1 -F '.file 1 "' "$P1" 2>/dev/null | sed 's/^[[:space:]]*\.file 1 "//; s/"$//')
  P2_EMB_SRC=$(grep -m1 -F '.file 1 "' "$P2" 2>/dev/null | sed 's/^[[:space:]]*\.file 1 "//; s/"$//')
  meta path_contract.p1_embedded_src "$P1_EMB_SRC"
  meta path_contract.p2_embedded_src "$P2_EMB_SRC"
  meta path_contract.embedded_src_equal "$([ "$P1_EMB_SRC" = "$P2_EMB_SRC" ] && echo 1 || echo 0)"
  P1_EMB_EQ_INPUT=0
  if [ "$P1_EMB_SRC" = "$SRC_REAL" ] || [ "$P1_EMB_SRC" = "$SRC" ]; then P1_EMB_EQ_INPUT=1; fi
  meta path_contract.embedded_src_matches_input "$P1_EMB_EQ_INPUT"
  if [ "$P1_EMB_SRC" != "$P2_EMB_SRC" ]; then
    failrun "源路径契约破坏：P1/P2 内嵌源路径不同（$P1_EMB_SRC vs $P2_EMB_SRC）：固定点判据不可比"
  fi
  printf 'artifact%spath%slines%sbytes%ssha256%sstate\n' "$TAB" "$TAB" "$TAB" "$TAB" "$TAB" > "$RESULTS/fixedpoint.tsv"
  fp_row() { printf '%s%s%s%s%s%s%s%s%s%s%s\n' "$1" "$TAB" "$2" "$TAB" "$3" "$TAB" "$4" "$TAB" "$5" "$TAB" "$6" >> "$RESULTS/fixedpoint.tsv"; }
  FIRST_DIFF=0; DIFF_LINES=0; HUNKS=0; PATH_ONLY=0
  if [ "$INJECT_DIFF" = "p2" ]; then
    printf '# INJECTED-P2-DIFF-SELFTEST\n' >> "$P2"
    say "      !! --inject-diff p2：已向 P2 注入一行差异（仅失败路径自测，证据不可信）"
  fi
  FP_EQ=0
  if cmp -s "$P1" "$P2"; then
    FP_EQ=1
    say "      P1 == P2：$(wc -l < "$P1") 行 asm 逐字节相同（sha256=$(sha_of "$P1" | cut -c1-16)...）"
  else
    say "      P1 != P2：差异定位"
    locate_diff "$P1" "$P2" "$RESULTS/diff.json" || true
    diff -u "$P1" "$P2" > "$RESULTS/diff.patch" 2>/dev/null || true
    FIRST_DIFF=0; DIFF_LINES=0; HUNKS=0; PATH_ONLY=0
    if [ -f "$RESULTS/diff.json" ]; then
      FIRST_DIFF=$(grep -m1 '"first_diff_line"' "$RESULTS/diff.json" | cut -d: -f2 | tr -d ' ,')
      DIFF_LINES=$(grep -m1 '"diff_lines"' "$RESULTS/diff.json" | cut -d: -f2 | tr -d ' ,')
      HUNKS=$(grep -m1 '"hunks"' "$RESULTS/diff.json" | cut -d: -f2 | tr -d ' ,')
      grep -q '"path_only": true' "$RESULTS/diff.json" && PATH_ONLY=1
    fi
    say "      diff: first_line=$FIRST_DIFF diff_lines=$DIFF_LINES hunks=$HUNKS path_only=$PATH_ONLY"
    say "      patch: $RESULTS/diff.patch"
    if [ "$PATH_ONLY" = "1" ]; then
      say "      => 差异全部是源路径相关行：P1/P2 未在同一绝对路径上编译（本 harness 构造上不应发生；多见于跨 work 目录比较归档产物）"
    fi
    meta fixedpoint.first_diff_line "$FIRST_DIFF"
    meta fixedpoint.diff_lines "$DIFF_LINES"
    meta fixedpoint.hunks "$HUNKS"
    meta fixedpoint.path_only "$PATH_ONLY"
  fi
  meta fixedpoint.p1_p2_equal "$FP_EQ"
  fp_row P1 "$P1" "$(wc -l < "$P1")" "$(wc -c < "$P1")" "$(sha_of "$P1")" "$([ "$FP_EQ" = "1" ] && echo equal || echo differ)"
  fp_row P2 "$P2" "$(wc -l < "$P2")" "$(wc -c < "$P2")" "$(sha_of "$P2")" "$([ "$FP_EQ" = "1" ] && echo equal || echo differ)"
    # Link gen-3 with the same fixed intermediate path and compare binaries.
  STAGE_T0=$(now_ns)
  assemble_and_link "$P2" "$STAGE3" compiler || failrun "stage3 link failed (as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err"))"
  record_assembler s3_build "$GEN/as.err"
  if [ "$INJECT_DIFF" = "bin" ]; then
    printf 'X' >> "$STAGE3"
    say "      !! --inject-diff bin：已向 stage3 注入一个字节（仅失败路径自测，证据不可信）"
  fi
  S3_BYTES=$(wc -c < "$STAGE3")
  S3_SHA=$(sha_of "$STAGE3")
  if cmp -s "$S2" "$STAGE3"; then BIN_EQ=1; fi
  say "      stage3: ${S3_BYTES}B sha256=${S3_SHA:0:16}... stage2==stage3=$BIN_EQ"
  meta s3_build.ok 1
  meta s3_build.bytes "$S3_BYTES"
  meta s3_build.sha256 "$S3_SHA"
  meta fixedpoint.binaries_equal "$BIN_EQ"
  meta s3_build.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
  fp_row stage2 "$S2" 0 "$S2_BYTES" "$S2_SHA" "$([ "$BIN_EQ" = "1" ] && echo equal || echo differ)"
  fp_row stage3 "$STAGE3" 0 "$S3_BYTES" "$S3_SHA" "$([ "$BIN_EQ" = "1" ] && echo equal || echo differ)"
  if [ "$FP_EQ" = "1" ] && [ "$BIN_EQ" = "0" ]; then
    say "      WARN: asm 相同但二进制不同 —— 链接链不确定性（as/cc/ld 版本或中间路径）"
  fi
  say ""
  # [8/8] Optional corpus asm diff (gen-1 vs gen-2).
  if [ -n "$CORPUS_DIR" ]; then
    say "[8/8] corpus cross-check: $CORPUS_DIR (limit $CORPUS_LIMIT)"
    printf 'file%ss1_rc%ss2_rc%sasm_equal%srun_equal%srun_rc1%srun_rc2%sstate\n' "$TAB" "$TAB" "$TAB" "$TAB" "$TAB" "$TAB" "$TAB" > "$RESULTS/corpus.tsv"
    if [ "$FP_EQ" != "1" ] || [ "$BIN_EQ" != "1" ]; then
      say "      SKIP：fixed point 未成立，差分对拍无意义"
      meta corpus.skipped 1
    else
      meta corpus.skipped 0
      n=0
      for f in "$CORPUS_DIR"/*.py; do
        [ -f "$f" ] || continue
        [ "$n" -ge "$CORPUS_LIMIT" ] && break
        n=$((n + 1))
        CORPUS_TOTAL=$((CORPUS_TOTAL + 1))
        rm -f "$GEN/c1.s" "$GEN/c2.s"
        "$S1" "$f" "$GEN/c1.s" "--mode=$MODE" 2> /dev/null
        c1_rc=$?
        "$S2" "$f" "$GEN/c2.s" "--mode=$MODE" 2> /dev/null
        c2_rc=$?
        state=skip; equal=0; run_state=-; run_equal=-; run_rc1=-; run_rc2=-
        if [ "$c1_rc" = "0" ] && [ "$c2_rc" = "0" ] && [ -s "$GEN/c1.s" ] && [ -s "$GEN/c2.s" ]; then
          CORPUS_COMPARED=$((CORPUS_COMPARED + 1))
          if cmp -s "$GEN/c1.s" "$GEN/c2.s"; then equal=1; state=equal; else state=differ; CORPUS_DIFF=$((CORPUS_DIFF + 1)); fi
                    # Also verify runtime parity when equivalence checking is enabled.
          if [ "$EQUIV" = "1" ] && [ "$state" = "equal" ]; then
            behavior_cmp "$GEN/c1.s" "$GEN/c2.s"
            run_state=$RC_STATE; run_rc1=$RC_RC1; run_rc2=$RC_RC2
            if [ "$RC_STATE" = "equal" ]; then run_equal=1; else
              run_equal=0; state="run_$RC_STATE"; CORPUS_DIFF=$((CORPUS_DIFF + 1)); CORPUS_RUN_DIFF=$((CORPUS_RUN_DIFF + 1))
            fi
          fi
        elif [ "$c1_rc" != "$c2_rc" ]; then
          state=rc_mismatch; CORPUS_DIFF=$((CORPUS_DIFF + 1))
        fi
        rel=${f#"$ROOT"/}
        printf '%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s\n' "$rel" "$TAB" "$c1_rc" "$TAB" "$c2_rc" "$TAB" "$equal" "$TAB" "$run_equal" "$TAB" "$run_rc1" "$TAB" "$run_rc2" "$TAB" "$state" >> "$RESULTS/corpus.tsv"
      done
      say "      corpus: total=$CORPUS_TOTAL compared=$CORPUS_COMPARED diff=$CORPUS_DIFF"
      meta corpus.total "$CORPUS_TOTAL"
      meta corpus.compared "$CORPUS_COMPARED"
      meta corpus.diff "$CORPUS_DIFF"
      meta corpus.run_diff "$CORPUS_RUN_DIFF"
    fi
    say ""
  fi
  # [9/9] Behavioral equivalence regression (gen-2 vs gen-1).
  if [ "$EQUIV" = "1" ]; then
    say "[9/9] 行为等价回归（stage1 vs stage2：stdout+rc；mode=$EQUIV_MODE；e2e≤$EQUIV_E2E，bench≤$EQUIV_BENCH）"
    printf 'kind%sname%sresult%sasm_equal%sout_equal%src_equal%sdetail\n' "$TAB" "$TAB" "$TAB" "$TAB" "$TAB" "$TAB" > "$RESULTS/equiv.tsv"
    if [ "$FP_EQ" != "1" ] || [ "$BIN_EQ" != "1" ]; then
      say "      SKIP：fixed point 未成立，行为不等价的归因无意义"
      meta equiv.skipped 1
    else
      meta equiv.skipped 0
      guard_wait || failrun "standalone -O2 regression: $WORK/standalone.json"
      EQ_T0=$(now_ns)
            # 9a) Sampled e2e cases.
      if [ "$EQUIV_E2E" -gt 0 ] && [ -d "$ROOT/tests/compiler/e2e_cases" ]; then
        EQ_FILES=( "$ROOT"/tests/compiler/e2e_cases/*.py )
        if [ -e "${EQ_FILES[0]:-}" ]; then
          EQ_TOTAL_FILES=${#EQ_FILES[@]}
          EQ_LIMIT=$EQUIV_E2E
          [ "$EQ_LIMIT" -gt "$EQ_TOTAL_FILES" ] && EQ_LIMIT=$EQ_TOTAL_FILES
          EQ_K=0
          while [ "$EQ_K" -lt "$EQ_LIMIT" ]; do
            EQ_IDX=$(( EQ_K * EQ_TOTAL_FILES / EQ_LIMIT ))
            EQ_F=${EQ_FILES[$EQ_IDX]}
            equiv_submit e2e "$(basename "$EQ_F" .py)" "$EQ_F"
            EQ_K=$((EQ_K + 1))
          done
        fi
      fi
            # 9b) Sampled benchmark cases (compilable subset ordered first).
      if [ "$EQUIV_BENCH" -gt 0 ]; then
        EQ_BENCH=(collatz fib mandelbrot sieve binary_trees fannkuch fasta matmul nbody nqueens spectral_norm wordfreq)
        EQ_TOTAL_FILES=${#EQ_BENCH[@]}
        EQ_LIMIT=$EQUIV_BENCH
        [ "$EQ_LIMIT" -gt "$EQ_TOTAL_FILES" ] && EQ_LIMIT=$EQ_TOTAL_FILES
        EQ_K=0
        while [ "$EQ_K" -lt "$EQ_LIMIT" ]; do
          EQ_IDX=$EQ_K
          EQ_N=${EQ_BENCH[$EQ_IDX]}
          EQ_F=$ROOT/bench/compare/$EQ_N.py
          [ -f "$EQ_F" ] && equiv_submit bench "$EQ_N" "$EQ_F"
          EQ_K=$((EQ_K + 1))
        done
      fi
      equiv_flush
      meta equiv.ms "$(( ($(now_ns) - EQ_T0) / 1000000 ))"
      say "      equiv: total=$EQ_TOTAL compared=$EQ_COMPARED diff=$EQ_DIFF skip=$EQ_SKIP asm_diff=$EQ_ASM_DIFF"
      meta equiv.total "$EQ_TOTAL"
      meta equiv.compared "$EQ_COMPARED"
      meta equiv.rejected "$EQ_REJECTED"
      meta equiv.diff "$EQ_DIFF"
      meta equiv.skip "$EQ_SKIP"
      meta equiv.asm_diff "$EQ_ASM_DIFF"
    fi
    say ""
  fi
fi
# Summary verdict and JSON output.
if [ "$STANDALONE" = 1 ]; then
  guard_wait || failrun "standalone -O2 regression: $WORK/standalone.json"
  meta standalone.verified 1
fi
RESULT=failed
EXIT_CODE=1
if [ "$NOT_READY" = "1" ]; then
  RESULT=not_ready
    # Gate mode treats not-ready as a regression.
  if [ "$FIXEDPOINT" = "1" ]; then EXIT_CODE=1; else EXIT_CODE=3; fi
elif [ "$FP_EQ" = "0" ]; then
  RESULT=asm_mismatch
elif [ "$BIN_EQ" = "0" ]; then
  RESULT=binary_mismatch
elif [ "$CORPUS_DIFF" != "0" ]; then
  RESULT=corpus_mismatch
elif [ "$EQ_DIFF" != "0" ]; then
  RESULT=behavior_mismatch
else
  RESULT=verified
  EXIT_CODE=0
fi
meta verdict.result "$RESULT"
meta verdict.fixed_point "$FP_EQ"
meta verdict.binaries_equal "$BIN_EQ"
meta verdict.corpus_diff "$CORPUS_DIFF"
meta verdict.corpus_run_diff "$CORPUS_RUN_DIFF"
meta verdict.equiv_diff "$EQ_DIFF"
meta cache.hit 0
say "======================================================================="
say "summary"
say "  [1] amalgam          : $AMALG_LINES lines / $AMALG_BYTES bytes sha256=${AMALG_SHA:0:16}..."
S1_DET_SHOW=$S1_DET; [ "$S1_DET" = "-1" ] && S1_DET_SHOW=skip
say "  [2] stage1 build     : ${S1_BYTES}B sha256=${S1_SHA:0:16}... deterministic=$S1_DET_SHOW"
if [ "$NOT_READY" = "0" ]; then
  P1_DET_SHOW=$P1_DET; [ "$P1_DET" = "-1" ] && P1_DET_SHOW=skip
  P2_DET_SHOW=$P2_DET; [ "$P2_DET" = "-1" ] && P2_DET_SHOW=skip
  say "  [3] stage1 smoke     : mode=$SMOKE_MODE stdout_ok=$SMOKE_OUT_OK"
  say "  [4] stage1 selfapply : state=$P1_STATE asm=${P1_BYTES}B det=$P1_DET_SHOW"
  say "  [5] stage2 build     : ${S2_BYTES}B smoke_ok=$S2_SMOKE_OK"
  say "  [6] stage2 selfapply : state=$P2_STATE asm=${P2_BYTES}B det=$P2_DET_SHOW"
  if [ "$FP_EQ" = "1" ]; then
    say "  [7] fixed point     : P1==P2=1（$(wc -l < "$P1") 行逐字节）stage2==stage3=$BIN_EQ"
  else
    say "  [7] fixed point     : FAIL P1!=P2 first-diff=line $FIRST_DIFF diff_lines=$DIFF_LINES hunks=$HUNKS path_only=$PATH_ONLY（patch: $RESULTS/diff.patch）"
  fi
  [ -n "$CORPUS_DIR" ] && say "  [8] corpus           : total=$CORPUS_TOTAL compared=$CORPUS_COMPARED diff=$CORPUS_DIFF run_diff=$CORPUS_RUN_DIFF"
  if [ "$EQUIV" = "1" ]; then
    say "  [9] behavior equiv   : total=$EQ_TOTAL compared=$EQ_COMPARED rejected=$EQ_REJECTED diff=$EQ_DIFF skip=$EQ_SKIP asm_diff=$EQ_ASM_DIFF"
  fi
else
  say "  [3] stage1 smoke     : mode=$SMOKE_MODE stdout_ok=$SMOKE_OUT_OK"
  say "  [4] stage1 selfapply : BLOCKED（fail-closed）首错：$P1_ERR"
fi
say "  json               : $JSON_PATH"
if [ -n "$CACHE_DIR" ]; then say "  cache              : $CACHE_DIR"; fi
say "  docs               : docs/arch/94-r40-stage2-prep.md"
case "$RESULT" in
  verified) say "RESULT: OK（stage2 fixed-point 已验证：P1==P2、stage2==stage3$( [ "$EQUIV" = "1" ] && echo "、行为等价 $EQ_COMPARED/$EQ_TOTAL" )）" ;;
  not_ready)
    if [ "$FIXEDPOINT" = "1" ]; then
      say "RESULT: FAIL（闸门：stage1 无法自编译自举源码 = fixed-point 回归；首错：$P1_ERR）"
    else
      say "RESULT: NOT READY（stage1 无法自编译；fail-closed 自洽。缺口见 probes.tsv / docs §6）"
    fi ;;
  asm_mismatch) say "RESULT: FAIL（stage2 可达但 P1!=P2：自举产物未达不动点；first-diff=line $FIRST_DIFF，差异见 $RESULTS/diff.patch）" ;;
  binary_mismatch) say "RESULT: FAIL（asm 一致但 stage2/stage3 二进制不同：链接确定性缺口）" ;;
  corpus_mismatch) say "RESULT: FAIL（--corpus 差分语料不一致：diff=$CORPUS_DIFF run_diff=$CORPUS_RUN_DIFF）" ;;
  behavior_mismatch) say "RESULT: FAIL（行为等价回归失败：diff=$EQ_DIFF/$EQ_TOTAL（stdout/rc/编译接受性）；明细 $RESULTS/equiv.tsv）" ;;
  *) say "RESULT: FAIL" ;;
esac
if [ "$EXIT_CODE" = "3" ] && [ "$REQUIRE_FP" = "1" ]; then
  say "  (--require-fixedpoint：未就绪按失败处理)"
  json_summary 1
  exit 1
fi
if [ "$EXIT_CODE" = "3" ] && [ "$EXPECT_NOT_READY" = "1" ]; then
  json_summary 0
  exit 0
fi
json_summary "$EXIT_CODE"
# Cache verified verdicts only; never write cache during --inject-diff.
if [ "$EXIT_CODE" = "0" ] && [ -n "$CACHE_DIR" ] && [ -z "$INJECT_DIFF" ]; then
  cp "$JSON_PATH" "$FP_CACHE_FILE.tmp.$$" && mv "$FP_CACHE_FILE.tmp.$$" "$FP_CACHE_FILE"     && say "cache: 写入 $FP_CACHE_FILE（同指纹下次 ~1s 复用；--no-cache 强制重跑）"
fi
exit "$EXIT_CODE"
