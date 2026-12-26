#!/usr/bin/env bash
# Backend diff harness: compare self-built emitter IR/asm byte-for-byte against reference -O0 output.
# Usage: bash tools/selfhost_asm_diff.sh [compiler] [case_dir] [--canonical|--corpus] [--run-sample N] [--jobs N]
# Exit codes: 0 pass, 1 mismatch/failure, 2 contract/env error.
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
MODE=ir
POS=()
RUN_SAMPLE=1
JOBS=${SELFHOST_ASM_JOBS:-16}
while [ $# -gt 0 ]; do
  case "$1" in
    --canonical) MODE=canonical; shift ;;
    --ir) MODE=ir; shift ;;
    --corpus) MODE=corpus; shift ;;
    --run-sample) RUN_SAMPLE=${2:-}; shift 2 ;;
    --run-sample=*) RUN_SAMPLE=${1#*=}; shift ;;
    --jobs) JOBS=${2:-16}; shift 2 ;;
    --jobs=*) JOBS=${1#*=}; shift ;;
    *) POS+=("$1"); shift ;;
  esac
done
case "$RUN_SAMPLE" in
  ''|*[!0-9]*|0) echo "selfhost_asm_diff: --run-sample 需要正整数（收到 '$RUN_SAMPLE'）" >&2; exit 2 ;;
esac
PYADAMAS=${POS[0]:-$ROOT/build/lead/pyadamas}
CASE_DIR=${POS[1]:-$ROOT/tests/compiler/asm_cases}
if [ "$MODE" = "corpus" ] && [ ${#POS[@]} -lt 2 ]; then
  CASE_DIR=$ROOT/tests/run
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-asm-diff.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

if [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_asm_diff: stage0 compiler not found: $PYADAMAS" >&2
  exit 2
fi

# Fixed simplified -O0 contract env so reference output matches the self-built emitter.
export PYADAMAS_NO_RA=1
export PYADAMAS_FWD_TEMP=0
export PYADAMAS_SLOT_FWD=0
export PYADAMAS_FWD_GLOBAL=0
export PYADAMAS_CALL_LEA=0
export PYADAMAS_INT_TESTFUSE=0
export PYADAMAS_STG_FWD=0
export PYADAMAS_LEN_CMP=0
export PYADAMAS_IDX_FAST=0
export PYADAMAS_RA_SLOTALIAS=0
# Keep rc_dec lowering (disable rc_dec_exit elision) for contract parity.
export PYADAMAS_EXIT_DEC_ELIDE=0
# Inline <10 int-to-str table matches asm_emit.py; keep range lookup disabled.
export PYADAMAS_STR_INT_INLINE=1
export PYADAMAS_I2S_RANGE=0
# Disable runtime type tags so reference and emitted output share the same ABI.
export PYADAMAS_TYPE_TAGS=0

# Enable .ir output explicitly for canonical/corpus diffs.
export CANON_IR_TEXT=1

# Verify the reference compiler IR dump includes source line numbers.
if [ -n "${SELFHOST_ASM_PROBE:-}" ] && [ -f "$SELFHOST_ASM_PROBE" ]; then
  PROBE=$SELFHOST_ASM_PROBE
else
  PROBE=$CASE_DIR/params_add.py
  if [ ! -f "$PROBE" ]; then PROBE=$(ls "$CASE_DIR"/*.py 2>/dev/null | head -1); fi
fi
if [ -z "${PROBE:-}" ] || [ ! -f "$PROBE" ]; then
  echo "selfhost_asm_diff: no probe case under $CASE_DIR" >&2
  exit 2
fi
if [ "${SELFHOST_CANON_SINGLE:-0}" != 1 ] && ! "$PYADAMAS" ir -O0 "$PROBE" 2>/dev/null | grep -q '  ; @'; then
  echo "selfhost_asm_diff: stage0 的 IR dump 没有行号注解（'  ; @N'）。" >&2
  echo "  本脚本要求 R29 版 stage0（src/ir/ir.cpp dump_ir 的行号改动）；" >&2
  echo "  请重建 stage0（例如私有构建目录 build/asm2）后重跑。" >&2
  exit 2
fi

PC_BIN="$TMP/pa_compiler"
if [ "${SELFHOST_CANON_SINGLE:-0}" = "1" ] && [ -x "${SELFHOST_PA_REUSE:-/nonexistent}" ]; then
    # Parallel worker reuses the parent-built compiler binary.
  PC_BIN="$SELFHOST_PA_REUSE"
  echo "[build] pa compiler: reuse"
elif [ "$MODE" = "canonical" ] || [ "$MODE" = "corpus" ]; then
    # Single source of truth for splice order (explicit file list, no globs).
  echo "[build] pa compiler canonical = selfhost_manifest --emit compiler（parser+asm+lower+pc）"
  python3 "$ROOT/tools/selfhost_manifest.py" --emit compiler --abi-dir "$TMP" > "$TMP/pa_compiler_src.py" || exit 2
    # Cache compiled emitter by source, runtime object, and env digest.
  PC_CACHE=${SELFHOST_PA_CACHE_DIR:-$ROOT/build/selfhost/pa-cache}
  mkdir -p "$PC_CACHE" 2>/dev/null || true
    # Include rt.o digest because the same compiler binary may be relinked against a new runtime.
  PC_KEY=$( (cat "$TMP/pa_compiler_src.py" "$TMP/_pa_jobs.cpya"; sha256sum "$PYADAMAS" "$(dirname "$PYADAMAS")/rt.o" 2>/dev/null;
             env | LC_ALL=C sort | grep -E '^(PYADAMAS_|CANON_)') | sha256sum | cut -d' ' -f1)
  PC_CACHED="$PC_CACHE/pa_compiler_$PC_KEY"
  if [ -d "$PC_CACHE" ]; then
    exec {pc_lock}>"$PC_CACHED.lock" && flock "$pc_lock" || exit 2
  fi
  if [ -x "$PC_CACHED" ] && [ -s "$PC_CACHED.sha" ] &&
     [ "$(sha256sum < "$PC_CACHED")" = "$(<"$PC_CACHED.sha")" ]; then
    cp "$PC_CACHED" "$PC_BIN" || exit 2
    echo "[build] pa compiler: cache hit ($PC_KEY)"
  else
    if ! "$PYADAMAS" build -O1 -o "$TMP/pa_compiler" "$TMP/pa_compiler_src.py" 2> "$TMP/build.err"; then
      echo "selfhost_asm_diff: canonical pa_compiler build failed" >&2
      head -10 "$TMP/build.err" >&2
      exit 1
    fi
    if [ -d "$PC_CACHE" ]; then
      cp "$PC_BIN" "$PC_CACHED.tmp.$$" && sha256sum < "$PC_CACHED.tmp.$$" > "$PC_CACHED.sha" &&
        mv -f "$PC_CACHED.tmp.$$" "$PC_CACHED" || echo "WARN: pa cache write failed" >&2
    fi
  fi
  if [ -n "${pc_lock:-}" ]; then exec {pc_lock}>&-; fi
else
  echo "[build] pa asm emitter = selfhost_manifest --emit asm_ir（asm 8 段显式顺序）"
  python3 "$ROOT/tools/selfhost_manifest.py" --emit asm_ir > "$TMP/pa_asm_src.py" || exit 2
  if ! "$PYADAMAS" build -O1 -o "$TMP/pa_asm" "$TMP/pa_asm_src.py"; then
    echo "selfhost_asm_diff: pa emitter build failed" >&2
    echo "  注：IR 模式（无 --canonical）自 R62+ 起已知不可用（asm 段引用 lower 侧类型助手，见" >&2
    echo "  docs/arch/150-r63-results.md 已知问题）；自举对拍请用 --canonical（闸门使用的口径）。" >&2
    exit 1
  fi
fi

if [ "$MODE" = canonical ] && [ "${SELFHOST_CANON_SINGLE:-0}" != 1 ]; then
  unset SELFHOST_TRAIN_PACK
  if [ -n "${PYADAMAS_TRAIN_REF_CACHE:-}" ]; then
    python3 "$ROOT/tools/selfhost_refs.py" --stage0 "$PYADAMAS" --cases "$CASE_DIR" \
      --cache "$PYADAMAS_TRAIN_REF_CACHE" --jobs "$JOBS" --opt 0 --out "$TMP/pack" || exit 2
    export SELFHOST_TRAIN_PACK="$TMP/pack"
  fi
fi

if [ "$MODE" = "canonical" ] && [ "${SELFHOST_CANON_SINGLE:-0}" != "1" ] &&
   [ "${SELFHOST_CANON_SEQ:-0}" != "1" ] && [ "$JOBS" -gt 1 ]; then
    # Run canonical cases in parallel with isolated per-case temp dirs.
  echo "[parallel] canonical: $(ls "$CASE_DIR"/*.py | wc -l) 例 × jobs=$JOBS（复用 pa_compiler）"
  PARDIR="$TMP/par"; mkdir -p "$PARDIR"
  i=0
  : > "$PARDIR/list"
  for f in "$CASE_DIR"/*.py; do
        # Preserve original path (for relative imports/lines) and global index for sampling.
    printf '%s\0%s\0' "$i" "$f" >> "$PARDIR/list" || exit 2
    i=$((i + 1))
  done
  export SELFHOST_CANON_SINGLE=1
  export SELFHOST_PA_REUSE="$TMP/pa_compiler"
  export SELFHOST_ASM_PROBE="$PROBE"
  xargs -0 -P "$JOBS" -n 2 bash -c '
    SELFHOST_CASE_OFFSET="$6" SELFHOST_CASE_PATH="$7" bash "$1" "$2" "$3" --canonical \
      --run-sample "$4" > "$5/$6.log" 2>&1' _ \
    "$0" "$PYADAMAS" "$CASE_DIR" "$RUN_SAMPLE" "$PARDIR" < "$PARDIR/list"
  par_rc=$?
  unset SELFHOST_CANON_SINGLE SELFHOST_PA_REUSE SELFHOST_ASM_PROBE
  cat "$PARDIR"/*.log > "$TMP/par.log" 2>/dev/null || true
  [ -n "${SELFHOST_ASM_KEEP:-}" ] && cp "$TMP/par.log" "$SELFHOST_ASM_KEEP" 2>/dev/null || true
  pass=$(grep -c '^  OK ' "$TMP/par.log" || true)
  fail=$(grep -c '^  FAIL ' "$TMP/par.log" || true)
  irpass=$(grep -o 'ir_ok=[0-9]*' "$TMP/par.log" | cut -d= -f2 | awk '{s+=$1} END{print s+0}')
  rpass=$(grep -o 'runtime_ok=[0-9]*' "$TMP/par.log" | cut -d= -f2 | awk '{s+=$1} END{print s+0}')
  rskip=$(grep -o 'runtime_skip=[0-9]*' "$TMP/par.log" | cut -d= -f2 | awk '{s+=$1} END{print s+0}')
  rsample=$(grep -o 'runtime_sampled=[0-9]*' "$TMP/par.log" | cut -d= -f2 | awk '{s+=$1} END{print s+0}')
  total_lines=$(grep '^  OK ' "$TMP/par.log" | sed -n 's/.*(\([0-9]*\) asm lines.*/\1/p' | awk '{s+=$1} END{print s+0}')
  nskip=$(grep -c '^  SKIP ' "$TMP/par.log" || true)
  failed_cases=$(grep '^  FAIL ' "$TMP/par.log" | awk '{print $2}' | tr '\n' ' ')
  if [ $((pass + fail + nskip)) -ne "$i" ] || { [ "$par_rc" -ne 0 ] && [ "$fail" = 0 ]; }; then
    echo "canonical 子进程失败或用例不全: rc=$par_rc expected=$i pass=$pass fail=$fail skip=$nskip" >&2
    exit 1
  fi
  echo
  echo "selfhost lower canonical: pass=$pass fail=$fail skip=$nskip ir_ok=$irpass runtime_ok=$rpass runtime_skip=$rskip runtime_sampled=$rsample total_asm_lines=$total_lines"
  if [ "$fail" != "0" ]; then
    grep '^  FAIL ' "$TMP/par.log" | head -20 >&2
    echo "failed cases:$failed_cases" >&2
    exit 1
  fi
  exit 0
fi

if [ "$MODE" = "corpus" ]; then
    # Corpus scan: count canonical accepts, byte-exact IR matches, and byte-exact asm matches.
  nfiles=0; nskip=0; naccept=0; nir=0; nasm=0; nreject=0
  shopt -s nullglob
  for f in "$CASE_DIR"/*.py; do
    nfiles=$((nfiles + 1))
    src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
    if ! "$PYADAMAS" ir -O0 "$src" > "$TMP/c.ir" 2> "$TMP/c.irerr"; then
      nskip=$((nskip + 1)); continue
    fi
    if ! "$TMP/pa_compiler" "$src" "$TMP/c.s" --mode=canonical 2> "$TMP/c.err"; then
      nreject=$((nreject + 1)); continue
    fi
    naccept=$((naccept + 1))
    if cmp -s "$TMP/c.s.ir" "$TMP/c.ir"; then
      nir=$((nir + 1))
      if "$PYADAMAS" asm -O0 "$src" > "$TMP/c.ref" 2>/dev/null && cmp -s "$TMP/c.s" "$TMP/c.ref"; then
        nasm=$((nasm + 1))
      fi
    fi
  done
  echo
  echo "selfhost corpus scan: files=$nfiles stage0_skip=$nskip accepted=$naccept ir_identical=$nir asm_identical=$nasm rejected=$nreject"
  exit 0
fi

pass=0
fail=0
rpass=0
rskip=0
irpass=0
failed_cases=""
total_lines=0
cases_seen=0
rsample=0

shopt -s nullglob
if [ "${SELFHOST_CANON_SINGLE:-0}" = 1 ] && [ -n "${SELFHOST_CASE_PATH:-}" ]; then
  cases=("$SELFHOST_CASE_PATH"); cases_seen=$SELFHOST_CASE_OFFSET
else
  cases=("$CASE_DIR"/*.py)
fi
for f in "${cases[@]}"; do
  cases_seen=$((cases_seen + 1))
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  name=$(basename "$f" .py)
  rm -f "$TMP/case.ir" "$TMP/case.mine" "$TMP/case.mine2"
  if [ -n "${SELFHOST_TRAIN_PACK:-}" ] && [ "$MODE" = canonical ]; then
    cp "$SELFHOST_TRAIN_PACK/$name.py.ir" "$TMP/case.ir" || exit 2
  elif ! "$PYADAMAS" ir -O0 "$src" > "$TMP/case.ir" 2> "$TMP/ir.err"; then
    echo "  SKIP $name (stage0 ir failed)"
    continue
  fi
  if [ "$MODE" = "canonical" ]; then
    if ! "$PC_BIN" "$src" "$TMP/case.mine" --mode=canonical 2> "$TMP/emit.err"; then
      echo "  FAIL $name (canonical compiler: $(head -1 "$TMP/emit.err"))"
      fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
    fi
    if ! cmp -s "$TMP/case.mine.ir" "$TMP/case.ir"; then
      echo "  FAIL $name (lowered IR differs from stage0 ir: $(diff "$TMP/case.ir" "$TMP/case.mine.ir" | grep -c '^[<>]') diff lines)"
      diff "$TMP/case.ir" "$TMP/case.mine.ir" | head -8 | sed 's/^/      /'
      fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
    fi
    irpass=$((irpass + 1))
  else
    if ! "$TMP/pa_asm" "$TMP/case.ir" "$src" > "$TMP/case.mine" 2> "$TMP/emit.err"; then
      echo "  FAIL $name (pa emitter: $(head -1 "$TMP/emit.err"))"
      fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
    fi
  fi
  if [ -n "${SELFHOST_TRAIN_PACK:-}" ] && [ "$MODE" = canonical ]; then
    cp "$SELFHOST_TRAIN_PACK/$name.py.asm" "$TMP/case.ref" || exit 2
  elif ! "$PYADAMAS" asm -O0 "$src" > "$TMP/case.ref" 2> "$TMP/asm.err"; then
    echo "  SKIP $name (stage0 asm failed)"
    continue
  fi
  if ! diff -q "$TMP/case.ref" "$TMP/case.mine" > /dev/null; then
    echo "  FAIL $name (asm differs: $(diff "$TMP/case.ref" "$TMP/case.mine" | grep -c '^[<>]') diff lines)"
    diff "$TMP/case.ref" "$TMP/case.mine" | head -8 | sed 's/^/      /'
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
    # Verify emitted asm assembles with GNU as.
  if [ "${SELFHOST_ASM_QL:-0}" = "1" ]; then
    :
  elif command -v as > /dev/null 2>&1; then
    if ! as --64 -o "$TMP/case.o" "$TMP/case.mine" 2> "$TMP/as.err"; then
      echo "  FAIL $name (gnu as rejects emitted asm: $(head -1 "$TMP/as.err"))"
      fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
    fi
  fi
    # Verify emission determinism across two runs.
  if [ "${SELFHOST_ASM_QL:-0}" = "1" ]; then
    :
  elif [ "$MODE" = "canonical" ]; then
    "$PC_BIN" "$src" "$TMP/case.mine2" --mode=canonical 2>/dev/null
  else
    "$TMP/pa_asm" "$TMP/case.ir" "$src" > "$TMP/case.mine2" 2>/dev/null
  fi
  if [ "${SELFHOST_ASM_QL:-0}" != "1" ] && ! cmp -s "$TMP/case.mine" "$TMP/case.mine2"; then
    echo "  FAIL $name (emitter not deterministic)"
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  nl=$(wc -l < "$TMP/case.mine")
  total_lines=$((total_lines + nl))
    # Verify runtime stdout matches CPython byte-for-byte.
  run_ok="-"
  if [ "${SELFHOST_ASM_QL:-0}" = "1" ]; then
    run_ok="quick"
    rskip=$((rskip + 1))
  elif [ "$RUN_SAMPLE" -gt 1 ] && [ $(( (cases_seen - 1) % RUN_SAMPLE )) -ne 0 ]; then
        # Sampling skips only the reference-vs-CPython check; IR/asm/as/determinism always run.
    run_ok="run-sampled"; rsample=$((rsample + 1))
  elif command -v python3 > /dev/null 2>&1; then
    if "$PYADAMAS" build -O0 -o "$TMP/case.bin" "$src" > "$TMP/case.build" 2>&1; then
      ( cd "$(dirname "$src")" && "$TMP/case.bin" > "$TMP/case.out" 2>&1 )
      ( cd "$(dirname "$src")" && python3 "$src" > "$TMP/case.pyout" 2>&1 )
      if cmp -s "$TMP/case.out" "$TMP/case.pyout"; then
        run_ok="run-ok"; rpass=$((rpass + 1))
      else
        echo "  FAIL $name (runtime stdout != CPython)"
        diff "$TMP/case.pyout" "$TMP/case.out" | head -6 | sed 's/^/      /'
        fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
      fi
    else
      run_ok="run-skip"; rskip=$((rskip + 1))
    fi
  else
    run_ok="no-python3"; rskip=$((rskip + 1))
  fi
  if [ "$MODE" = "canonical" ]; then
    echo "  OK   $name ($nl asm lines, IR+asm byte-identical, $run_ok)"
  else
    echo "  OK   $name ($nl asm lines, byte-identical, $run_ok)"
  fi
  pass=$((pass + 1))
done

echo
if [ "$MODE" = "canonical" ]; then
  echo "selfhost lower canonical: pass=$pass fail=$fail ir_ok=$irpass runtime_ok=$rpass runtime_skip=$rskip runtime_sampled=$rsample total_asm_lines=$total_lines"
else
  echo "selfhost asm diff: pass=$pass fail=$fail runtime_ok=$rpass runtime_skip=$rskip runtime_sampled=$rsample total_asm_lines=$total_lines"
fi
if [ "$fail" != "0" ]; then
  echo "failed cases:$failed_cases" >&2
  exit 1
fi
exit 0
