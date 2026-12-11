#!/usr/bin/env bash
# tools/selfhost_io_e2e.sh —— R33 自举运行期 I/O 子集 e2e（open/read/write/close/ord/chr/sys.argv/str 方法）
#
# 流程（与 tools/selfhost_e2e.sh 同口径，用例集独立）：
#   1) 拼接 selfhost/{parser,asm_parse,asm_analysis,asm_emit,asm,lower_base,lower_expr,lower_stmt,pa_compiler}.py
#      -> stage0 编译成 pa_compiler（唯一构建者；顺序契约见各拆分段文件头）。
#   2) 对 tests/selfhost/io_cases/*.py 逐例：native 编译 -> cc 链接 -> 运行（带 <case>.args 的实参），
#      stdout + 退出码与 CPython 3 逐字节/逐值比对；两次发射 .s 逐字节（确定性）。
#   3) --mode=auto：canonical 拒绝时回退 native，产物 .s 与 native 逐字节相同、运行结果相同。
#   4) --mode=canonical：R37 起 canonical 子集含 import sys / ord / chr / str 下标与切片 /
#      BoolOp 值语义，部分 I/O 用例会被接受：接受时 IR/asm 必须与 stage0 -O0 逐字节一致、
#      链接运行 stdout+退出码等于 CPython、发射确定；仍拒绝的用例保持 fail-closed
#      （exit 2 且不产出 .s / .ir）——宁拒绝不静默。
#   5) stage0 交叉校验：同一 pa 源码 stage0 build -O0 运行也必须等于 CPython。
#
# 用法：bash tools/selfhost_io_e2e.sh [pyadamas]
#   默认 pyadamas=build/lead/pyadamas（找不到时回退主仓库）；退出码 0 全过 / 1 有失败 / 2 环境缺失。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${1:-}
if [ -z "$PYADAMAS" ]; then
  if [ -x "$ROOT/build/lead/pyadamas" ]; then
    PYADAMAS=$ROOT/build/lead/pyadamas
  elif [ -x "/src/luo-proj/pyadamas/build/lead/pyadamas" ]; then
    PYADAMAS=/src/luo-proj/pyadamas/build/lead/pyadamas
  fi
fi
CASES=$ROOT/tests/selfhost/io_cases
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-io.XXXXXX") || exit 2
trap 'rm -rf "$TMP"' EXIT

if [ -z "$PYADAMAS" ] || [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_io_e2e: stage0 compiler not found (pass path as \$1)" >&2
  exit 2
fi
for tool in cc python3 awk; do
  if ! command -v "$tool" > /dev/null 2>&1; then
    echo "selfhost_io_e2e: missing tool: $tool" >&2
    exit 2
  fi
done
RT_O=${SELFHOST_E2E_RT_O:-$(dirname "$PYADAMAS")/rt.o}
if [ ! -f "$RT_O" ]; then
  echo "selfhost_io_e2e: runtime object not found: $RT_O" >&2
  exit 2
fi

# canonical 全链的 -O0 口径：与 tools/selfhost_asm_diff.sh 相同的简化开关（canonical
# 的 lower.py 建模的就是这套开关下的 -O0 形态），对拍 stage0 ir/asm 时必须一致。
SELFHOST_IR_ENV="PYADAMAS_NO_RA=1 PYADAMAS_FWD_TEMP=0 PYADAMAS_SLOT_FWD=0 PYADAMAS_FWD_GLOBAL=0"
SELFHOST_IR_ENV="$SELFHOST_IR_ENV PYADAMAS_CALL_LEA=0 PYADAMAS_INT_TESTFUSE=0 PYADAMAS_STG_FWD=0"
SELFHOST_IR_ENV="$SELFHOST_IR_ENV PYADAMAS_LEN_CMP=0 PYADAMAS_IDX_FAST=0 PYADAMAS_RA_SLOTALIAS=0"
SELFHOST_IR_ENV="$SELFHOST_IR_ENV PYADAMAS_EXIT_DEC_ELIDE=0"
SELFHOST_IR_ENV="$SELFHOST_IR_ENV PYADAMAS_STR_INT_INLINE=1 PYADAMAS_I2S_RANGE=0"
echo "[build] pa_compiler = selfhost/{parser,asm,lower,pa_compiler}.py (amalgamation)"
{
  awk '/^def main\(\) -> int:$/{exit} {print}' "$ROOT/selfhost/parser.py"
  cat "$ROOT/selfhost/asm_parse.py" "$ROOT/selfhost/asm_analysis.py" "$ROOT/selfhost/asm_emit.py"
  awk '/^def main\(\) -> int:$/{exit} {print}' "$ROOT/selfhost/asm.py"
  cat "$ROOT/selfhost/lower_base.py" "$ROOT/selfhost/lower_expr.py" "$ROOT/selfhost/lower_stmt.py"
  cat "$ROOT/selfhost/pa_compiler.py"
} > "$TMP/pa_compiler_src.py"
if ! "$PYADAMAS" build -O2 -o "$TMP/pa_compiler" "$TMP/pa_compiler_src.py" 2> "$TMP/build.err"; then
  echo "selfhost_io_e2e: pa_compiler build failed:" >&2
  head -20 "$TMP/build.err" >&2
  exit 1
fi
echo "[build] ok ($(wc -l < "$TMP/pa_compiler_src.py") lines)"
echo

pass=0; fail=0; autop=0; autof=0; canp=0; canf=0; s0p=0; s0f=0
failed=""
printf "%-18s %-5s %-6s %-6s %-9s %8s %8s\n" "case" "e2e" "auto" "canon" "stage0" "cc_ms" "run_ms"
shopt -s nullglob
for f in "$CASES"/*.py; do
  name=$(basename "$f" .py)
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  args=()
  if [ -f "$CASES/$name.args" ]; then
    while IFS= read -r line; do
      [ -n "$line" ] && args+=("$line")
    done < "$CASES/$name.args"
  fi
  rm -f "$TMP/case.s" "$TMP/case.s2" "$TMP/case.auto.s" "$TMP/case.can.s" "$TMP/case.can.s.ir" \
        "$TMP/case.bin" "$TMP/case.auto" "$TMP/case.ref" "$TMP/case.no_such"
  ( cd "$TMP" && rm -f io_case_no_such_file.txt )

  # ---- native e2e ----
  ok=1
  if ! "$TMP/pa_compiler" "$src" "$TMP/case.s" 2> "$TMP/case.err"; then
    echo "  FAIL $name (compile: $(head -1 "$TMP/case.err"))"
    ok=0
  fi
  if [ "$ok" = "1" ]; then
    "$TMP/pa_compiler" "$src" "$TMP/case.s2" 2> /dev/null
    if ! cmp -s "$TMP/case.s" "$TMP/case.s2"; then
      echo "  FAIL $name (emitter not deterministic)"; ok=0
    fi
  fi
  cc_ms=0; run_ms=0
  if [ "$ok" = "1" ]; then
    t0=$(date +%s%N)
    if ! cc -O0 -o "$TMP/case.bin" "$TMP/case.s" "$RT_O" -lm -lpthread -ldl 2> "$TMP/cc.err"; then
      echo "  FAIL $name (cc: $(head -1 "$TMP/cc.err"))"; ok=0
    fi
    cc_ms=$(( ($(date +%s%N) - t0) / 1000000 ))
  fi
  got_rc=0; ref_rc=0
  if [ "$ok" = "1" ]; then
    ( cd "$TMP" && python3 "$src" "${args[@]}" > "$TMP/exp.txt" 2> /dev/null ); ref_rc=$?
    ( cd "$TMP" && rm -f io_case_no_such_file.txt && "$TMP/case.bin" "${args[@]}" > "$TMP/act.txt" 2> "$TMP/act.err" ); got_rc=$?
    if ! cmp -s "$TMP/act.txt" "$TMP/exp.txt"; then
      echo "  FAIL $name (stdout differs from CPython):"
      diff -u "$TMP/exp.txt" "$TMP/act.txt" | head -10 | sed 's/^/      /'
      ok=0
    elif [ "$got_rc" != "$ref_rc" ]; then
      echo "  FAIL $name (exit $got_rc != CPython $ref_rc)"
      ok=0
    fi
  fi
  if [ "$ok" = "1" ]; then pass=$((pass + 1)); else fail=$((fail + 1)); failed="$failed $name"; fi

  # ---- canonical 全链 ----
  # R37：canonical 子集已扩到 import sys / ord / chr / str 下标与切片 / BoolOp
  # 值语义，部分 I/O 用例会被接受。判定口径：**接受就必须逐字节对拍成立**
  # （IR 与 asm 都要等于 stage0 -O0，链接运行 stdout+退出码等于 CPython）；
  # 仍拒绝的用例保持 fail-closed（exit 2、不留产物）。任一分支失败都算 FAIL。
  canok=0
  cok=1
  rm -f "$TMP/case.can.s" "$TMP/case.can.s.ir" "$TMP/case.can.ir" "$TMP/case.can.ref.s"
  if "$TMP/pa_compiler" "$src" "$TMP/case.can.s" --mode=canonical 2> "$TMP/can.err"; then
    canok=1
    if ! env $SELFHOST_IR_ENV "$PYADAMAS" ir -O0 "$src" > "$TMP/case.can.ir" 2> /dev/null; then
      echo "  FAIL $name (canonical accepted but stage0 ir -O0 failed)"; cok=0
    elif ! cmp -s "$TMP/case.can.s.ir" "$TMP/case.can.ir"; then
      echo "  FAIL $name (canonical IR differs from stage0 ir -O0)"; cok=0
    elif ! env $SELFHOST_IR_ENV "$PYADAMAS" asm -O0 "$src" > "$TMP/case.can.ref.s" 2> /dev/null; then
      echo "  FAIL $name (stage0 asm -O0 failed)"; cok=0
    elif ! cmp -s "$TMP/case.can.s" "$TMP/case.can.ref.s"; then
      echo "  FAIL $name (canonical asm differs from stage0 asm -O0)"; cok=0
    elif ! "$TMP/pa_compiler" "$src" "$TMP/case.can.s2" --mode=canonical 2> /dev/null \
         || ! cmp -s "$TMP/case.can.s" "$TMP/case.can.s2"; then
      echo "  FAIL $name (canonical emitter not deterministic)"; cok=0
    elif ! cc -O0 -o "$TMP/case.can.bin" "$TMP/case.can.s" "$RT_O" -lm -lpthread -ldl 2> "$TMP/cancc.err"; then
      echo "  FAIL $name (canonical cc: $(head -1 "$TMP/cancc.err"))"; cok=0
    else
      ( cd "$TMP" && rm -f io_case_no_such_file.txt && "$TMP/case.can.bin" "${args[@]}" > "$TMP/can.txt" 2> /dev/null ); can_rc=$?
      if [ "$can_rc" != "$ref_rc" ] || ! cmp -s "$TMP/can.txt" "$TMP/exp.txt"; then
        echo "  FAIL $name (canonical run differs from CPython)"; cok=0
      fi
    fi
  else
    crc=$?
    if [ "$crc" != "2" ]; then
      echo "  FAIL $name (canonical exit $crc, expected 2)"; cok=0
    fi
    if [ -e "$TMP/case.can.s" ] || [ -e "$TMP/case.can.s.ir" ]; then
      echo "  FAIL $name (canonical left artifacts despite failure)"; cok=0
    fi
  fi
  if [ "$cok" = "1" ]; then canp=$((canp + 1)); else canf=$((canf + 1)); fi

  # ---- auto fallback ----
  # auto = 先 canonical，失败回退 native：接受时必须与 canonical 产物逐字节相同，
  # 拒绝时必须与 native 产物逐字节相同。
  aok=1
  exp_auto="$TMP/case.s"
  if [ "$canok" = "1" ]; then exp_auto="$TMP/case.can.s"; fi
  if ! "$TMP/pa_compiler" "$src" "$TMP/case.auto.s" --mode=auto 2> "$TMP/auto.err"; then
    echo "  FAIL $name (auto compile: $(head -1 "$TMP/auto.err"))"; aok=0
  elif ! cmp -s "$exp_auto" "$TMP/case.auto.s"; then
    if [ "$canok" = "1" ]; then
      echo "  FAIL $name (auto asm differs from canonical)"; aok=0
    else
      echo "  FAIL $name (auto asm differs from native)"; aok=0
    fi
  elif ! cc -O0 -o "$TMP/case.auto" "$TMP/case.auto.s" "$RT_O" -lm -lpthread -ldl 2> /dev/null; then
    echo "  FAIL $name (auto cc)"; aok=0
  else
    ( cd "$TMP" && rm -f io_case_no_such_file.txt && "$TMP/case.auto" "${args[@]}" > "$TMP/auto.txt" 2> /dev/null ); arc=$?
    if [ "$arc" != "$ref_rc" ] || ! cmp -s "$TMP/auto.txt" "$TMP/exp.txt"; then
      echo "  FAIL $name (auto run differs)"; aok=0
    fi
  fi
  if [ "$aok" = "1" ]; then autop=$((autop + 1)); else autof=$((autof + 1)); fi

  # ---- stage0 cross-check ----
  sok=1
  if ! "$PYADAMAS" build -O0 -o "$TMP/case.ref" "$src" 2> "$TMP/ref.err"; then
    echo "  FAIL $name (stage0 rejects this pa source: $(head -1 "$TMP/ref.err"))"; sok=0
  else
    ( cd "$TMP" && rm -f io_case_no_such_file.txt && "$TMP/case.ref" "${args[@]}" > "$TMP/ref.txt" 2> /dev/null ); rrc=$?
    if [ "$rrc" != "$ref_rc" ] || ! cmp -s "$TMP/ref.txt" "$TMP/exp.txt"; then
      echo "  FAIL $name (stage0 -O0 run differs from CPython)"; sok=0
    fi
  fi
  if [ "$sok" = "1" ]; then s0p=$((s0p + 1)); else s0f=$((s0f + 1)); fi

  res=FAIL; [ "$ok" = "1" ] && res=OK
  ares=FAIL; [ "$aok" = "1" ] && ares=OK
  cres=FAIL; [ "$cok" = "1" ] && cres=OK
  sres=FAIL; [ "$sok" = "1" ] && sres=OK
  printf "%-18s %-5s %-6s %-6s %-9s %8s %8s\n" "$name" "$res" "$ares" "$cres" "$sres" "$cc_ms" "$run_ms"
done
echo
negp=0; negf=0
for f in "$CASES/../io_neg_cases"/*.py; do
  [ -e "$f" ] || continue
  name=$(basename "$f" .py)
  rm -f "$TMP/neg.s"
  if "$TMP/pa_compiler" "$f" "$TMP/neg.s" 2> "$TMP/neg.err"; then
    echo "  FAIL neg $name (ACCEPTED; expected fail-closed)"
    negf=$((negf + 1))
  elif [ -e "$TMP/neg.s" ]; then
    echo "  FAIL neg $name (left .s artifact)"
    negf=$((negf + 1))
  else
    negp=$((negp + 1))
  fi
done
echo
echo "selfhost_io_e2e: e2e pass=$pass fail=$fail | auto pass=$autop fail=$autof | canonical pass=$canp fail=$canf | neg pass=$negp fail=$negf | stage0 pass=$s0p fail=$s0f"
if [ "$fail" != "0" ] || [ "$autof" != "0" ] || [ "$canf" != "0" ] || [ "$negf" != "0" ] || [ "$s0f" != "0" ]; then
  [ -n "$failed" ] && echo "failed: $failed" >&2
  exit 1
fi
exit 0
