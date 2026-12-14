#!/usr/bin/env bash
# tools/selfhost_asm_diff.sh —— 后端自举对拍（R29 IR->asm / R30 canonical 全链）
#
# 用法：bash tools/selfhost_asm_diff.sh [pyadamas] [case_dir] [--canonical] [--run-sample N]
#   默认 pyadamas=build/lead/pyadamas，case_dir=tests/compiler/asm_cases
#   --run-sample N  每 N 个用例做 1 次「与 CPython 运行等价」检查（默认 1=全查）。
#                   R39：--merge 的 T4 canonical 用 5——canonical 的真正判据是 IR/asm
#                   逐字节，run-ok 只是语料自检；抽样不改变失败判据（任一 run 不一致仍红）。
#
# 三种模式：
#   * 默认（ir 模式，R28/R29）：stage0 `ir -O0` 文本 -> asm 发射器（pa, stage0 编译）
#     -> 与 stage0 `asm -O0` 逐字节 diff；
#   * --canonical（R30 全链）：源码 -> pa_compiler --mode=canonical（AST ->
#     lower 忠实 stage0 IR 文本 -> asm 发射器）-> .s，同时把中间 IR
#     写 <out>.ir；对中间 IR 与 stage0 `ir -O0` 逐字节 diff，对 .s 与 stage0
#     `asm -O0` 逐字节 diff。这条链证明「lower 复刻的 IR 与后端发射都逐字节」。
#   * R39 拆分：asm 发射器 = asm_parse.py + asm_analysis.py + asm_emit.py + asm.py；
#     canonical 再拼 parser.py + lower_base/lower_expr/lower_stmt.py + pa_compiler.py。
#     顺序契约写在每个拆分段文件头；下面用显式文件列表，禁止 glob 排序。
#   * --corpus（R31 真语料扫描）：对 --corpus 后的目录（默认 tests/run）逐个源文件跑
#     canonical 全链，统计 fail-closed 接受数 / IR 逐字节数 / asm 逐字节数。这是
#     「子集扩到真语料」的口径；不做运行等价（逐字节相同即等价）。
#
# 每个用例的公共校验（两种模式相同）：
#   4) GNU as --64 独立汇编（语法/符号层面校验）；
#   5) 同一输入发射两次逐字节相同（确定性）；
#   6) `build -O0` 出的可执行文件 stdout = CPython3 的 stdout（运行等价）。
#
# 子集契约（见 docs/arch/69-selfhost-asm.md §5/§8、docs/arch/73-r30-lower.md）：
#   * 只对 -O0；
#   * 发射器/lower 建模的是 stage0 在下列『简化开关』下的 -O0 路径（脚本内固定 export）：
#     PYADAMAS_NO_RA=1 / PYADAMAS_FWD_TEMP=0 / PYADAMAS_SLOT_FWD=0 / PYADAMAS_FWD_GLOBAL=0
#     PYADAMAS_CALL_LEA=0 / PYADAMAS_INT_TESTFUSE=0 / PYADAMAS_STG_FWD=0
#     PYADAMAS_LEN_CMP=0 / PYADAMAS_IDX_FAST=0 / PYADAMAS_RA_SLOTALIAS=0
#   * stage0 必须包含 R29 的 IR 行号 dump（src/ir/ir.cpp dump_ir）；旧 stage0 直接报错。
#
# 退出码：全部用例逐字节一致且运行等价 = 0；任一失败 = 1；stage0 不满足契约 = 2。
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

# ── 子集契约：固定简化开关（ref 与 pa 侧消费同一份 IR，开关只影响 ref 的 -O0 形态）──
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
# R33：EXIT_DEC_ELIDE 默认翻回开后，-O0 IR 的全局释放从 pa_rc_dec 变 pa_rc_dec_exit，
# 属于 lower 期形态；固定关掉以保持 selfhost 契约（lower.py 目前只发 rc_dec）。
export PYADAMAS_EXIT_DEC_ELIDE=0
# R15/R27：str(int) 的 <10 驻留表内联快路径已由 selfhost/asm_emit.py 复刻（R39 i2s 修复），
# 固定开；「x % C 直接查表」形态（I2S_RANGE）未复刻，固定关以保证 ref 确定。
export PYADAMAS_STR_INT_INLINE=1
export PYADAMAS_I2S_RANGE=0
# R46：P2 运行期类型标签（tag ABI）尚未在 canonical 发射器建模；固定关掉让 ref 侧
# 走同一确定性形态（与 EXIT_DEC_ELIDE=0 同类的简化开关口径）。
export PYADAMAS_TYPE_TAGS=0

# R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；canonical/corpus 判据要读 <out>.ir，
# harness 显式开契约模式（A1；产物与生产默认逐字节相同）。
export CANON_IR_TEXT=1

# ── 契约自检：stage0 的 IR dump 必须带源行号 ──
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
  # 并行 canonical 子进程：复用父进程已构建/缓存的 pa_compiler（R60）。
  PC_BIN="$SELFHOST_PA_REUSE"
  echo "[build] pa compiler: reuse"
elif [ "$MODE" = "canonical" ] || [ "$MODE" = "corpus" ]; then
  # R43：拼接顺序的唯一来源 = tools/selfhost_manifest.py（显式文件列表，禁止 glob）。
  echo "[build] pa compiler canonical = selfhost_manifest --emit compiler（parser+asm+lower+pc）"
  python3 "$ROOT/tools/selfhost_manifest.py" --emit compiler --abi-dir "$TMP" > "$TMP/pa_compiler_src.py" || exit 2
  # R60：pa_compiler 构建缓存（源码/pyadamas 指纹命中直接复用；冷构 12-15s 是
  # 每次 canonical/micro 闸门的主要固定开销）。
  PC_CACHE=${SELFHOST_PA_CACHE_DIR:-$ROOT/build/selfhost/pa-cache}
  mkdir -p "$PC_CACHE" 2>/dev/null || true
  # 同一 stage0 可以重新链接不同的 rt.o。不能让旧运行库的编译器验证新候选。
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
  # R60：canonical 用例级并行（每个用例独立临时目录 + 复用 pa_compiler）。
  # 串联 572 例 ~120s；16 路并行后主要剩进程启动与逐例编译。
  echo "[parallel] canonical: $(ls "$CASE_DIR"/*.py | wc -l) 例 × jobs=$JOBS（复用 pa_compiler）"
  PARDIR="$TMP/par"; mkdir -p "$PARDIR"
  i=0
  : > "$PARDIR/list"
  for f in "$CASE_DIR"/*.py; do
    # 保留原始路径（含相对导入和行号），序号决定全局运行抽样，不能每个子进程从 0 起。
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
  # ── 真语料扫描：canonical 接受数 / IR 逐字节 / asm 逐字节 ──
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
    # 全链：源码 -> (lower -> IR) -> asm.py；中间 IR 落在 <out>.ir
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
  # 独立语法校验：发射的 asm 必须能被 GNU as 汇编
  if [ "${SELFHOST_ASM_QL:-0}" = "1" ]; then
    :
  elif command -v as > /dev/null 2>&1; then
    if ! as --64 -o "$TMP/case.o" "$TMP/case.mine" 2> "$TMP/as.err"; then
      echo "  FAIL $name (gnu as rejects emitted asm: $(head -1 "$TMP/as.err"))"
      fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
    fi
  fi
  # 确定性：同一输入发射两次必须逐字节相同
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
  # 运行等价：stage0 build -O0 的 stdout 必须与 CPython 逐字节一致
  run_ok="-"
  if [ "${SELFHOST_ASM_QL:-0}" = "1" ]; then
    run_ok="quick"
    rskip=$((rskip + 1))
  elif [ "$RUN_SAMPLE" -gt 1 ] && [ $(( (cases_seen - 1) % RUN_SAMPLE )) -ne 0 ]; then
    # R39 抽样：只跳过「stage0 产物 vs CPython」的语料自检；IR/asm 逐字节、
    # GNU as、发射确定性仍然全量检查，失败判据不变。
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
