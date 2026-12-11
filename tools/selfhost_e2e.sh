#!/usr/bin/env bash
# tools/selfhost_e2e.sh —— 自举编译器端到端对拍（lexer -> parser -> lower -> x86-64 asm -> 链接运行）
#
# 流程：
#   1) 源码拼接（amalgamation；R39 拆分后用显式文件列表）：selfhost/parser.py（含内置词法，去掉尾部 main）
#      + selfhost/asm_parse.py + asm_analysis.py + asm_emit.py + asm.py（去掉尾部 main）
#      + lower_base.py + lower_expr.py + lower_stmt.py + pa_compiler.py
#      → 单文件；stage0 编译成 pa_compiler 二进制（唯一构建者仍是 stage0）。
#      默认走 R29 native 后端（自包含 .s，可直接 cc 链接）；canonical 全链
#      （AST -> lower.py -> stage0 IR -> asm.py）由 tools/selfhost_asm_diff.sh --canonical 覆盖。
#   2) 每个用例：pa_compiler 生成 .s（--stats 打各段耗时）→ cc -O0 汇编链接 → 运行；
#      stdout + 退出码与 CPython 3 逐字节/逐值比对；同时校验两次发射 .s 逐字节相同（确定性）。
#      默认再做 stage0 交叉校验：同一份 pa 源码用 stage0 编译运行，输出也必须等于 CPython
#      （证明用例本身是合法 pa；SELFHOST_E2E_STAGE0=0 可关）。
#      R30 起链接 stage0 runtime（rt.o，位于 stage0 pyadamas 同目录）：
#      native 后端直接调用 runtime 的 pa_str_*/pa_list_*/pa_print_* 导出符号。
#   3) 负例（tests/selfhost/e2e_neg_cases/）：必须 exit 2、stderr 有 "pa_compiler:" 且不产出 .s
#      （fail-closed：不支持的结构绝不静默生成 asm）。
#   4) 汇总：用例通过表 + 各段耗时（parse/lower/emit）与 cc/run 耗时。
#
# 用法：bash tools/selfhost_e2e.sh [pyadamas] [case_glob]
#   默认 pyadamas=build/lead/pyadamas，case=tests/selfhost/e2e_cases/*.py
# 退出码：全部通过 0；有失败 1；环境缺失 2。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${1:-$ROOT/build/lead/pyadamas}
CASE_GLOB=${2:-$ROOT/tests/selfhost/e2e_cases/*.py}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-e2e.XXXXXX") || exit 2
trap 'rm -rf "$TMP"' EXIT

if [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_e2e: stage0 compiler not found: $PYADAMAS" >&2
  exit 2
fi
for tool in cc python3 awk; do
  if ! command -v "$tool" > /dev/null 2>&1; then
    echo "selfhost_e2e: missing tool: $tool" >&2
    exit 2
  fi
done

# R30：native 后端调用 stage0 runtime 的导出符号（str/list/float print）。
# rt.o 与 stage0 编译器同目录（build/lead/rt.o）；可用 SELFHOST_E2E_RT_O 覆盖。
RT_O=${SELFHOST_E2E_RT_O:-$(dirname "$PYADAMAS")/rt.o}
if [ ! -f "$RT_O" ]; then
  echo "selfhost_e2e: runtime object not found: $RT_O" >&2
  echo "  (expected next to the stage0 compiler; set SELFHOST_E2E_RT_O=... to override)" >&2
  exit 2
fi

# ---- 1) amalgamation + 构建 pa_compiler ----
# R30 起 lower 也并入单二进制（canonical 全链：AST -> 忠实 stage0 IR -> asm）；
# R39 起 asm/lower 各拆多段，下面按顺序契约用显式文件列表拼接（禁止 glob）。
echo "[build] pa compiler = parser + asm{_parse,_analysis,_emit,} + lower{_base,_expr,_stmt} + pa_compiler"
{
  awk '/^def main\(\) -> int:$/{exit} {print}' "$ROOT/selfhost/parser.py"
  cat "$ROOT/selfhost/asm_parse.py" "$ROOT/selfhost/asm_analysis.py" "$ROOT/selfhost/asm_emit.py"
  awk '/^def main\(\) -> int:$/{exit} {print}' "$ROOT/selfhost/asm.py"
  cat "$ROOT/selfhost/lower_base.py" "$ROOT/selfhost/lower_expr.py" "$ROOT/selfhost/lower_stmt.py"
  cat "$ROOT/selfhost/pa_compiler.py"
} > "$TMP/pa_compiler_src.py"
if ! "$PYADAMAS" build -O2 -o "$TMP/pa_compiler" "$TMP/pa_compiler_src.py" 2> "$TMP/build.err"; then
  echo "selfhost_e2e: pa_compiler build failed:" >&2
  head -20 "$TMP/build.err" >&2
  exit 1
fi
src_lines=$(wc -l < "$TMP/pa_compiler_src.py")
echo "[build] ok ($src_lines lines amalgamated)"
echo

# ---- 2) 逐用例 ----
pass=0
fail=0
skip=0
failed_cases=""
tot_parse=0
tot_lower=0
tot_emit=0
tot_cc=0
tot_run=0

printf "%-22s %-6s %9s %9s %9s %8s %8s\n" "case" "result" "parse_us" "lower_us" "emit_us" "cc_ms" "run_ms"
shopt -s nullglob
for f in $CASE_GLOB; do
  name=$(basename "$f")
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  rm -f "$TMP/case.s" "$TMP/case.s2" "$TMP/case.bin"

  # 2a) 编译（前端 + lower + 发射）
  if ! "$TMP/pa_compiler" "$src" "$TMP/case.s" --stats 2> "$TMP/case.stats"; then
    echo "  FAIL $name (compiler: $(grep -v '^stats' "$TMP/case.stats" | head -1))"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  stats=$(cat "$TMP/case.stats")
  parse_us=$(echo "$stats" | sed -n 's/.*parse_us=\([0-9]*\).*/\1/p')
  lower_us=$(echo "$stats" | sed -n 's/.*lower_us=\([0-9]*\).*/\1/p')
  emit_us=$(echo "$stats" | sed -n 's/.*emit_us=\([0-9]*\).*/\1/p')

  # 2b) 确定性：再发射一次必须逐字节相同
  "$TMP/pa_compiler" "$src" "$TMP/case.s2" 2> /dev/null
  if ! cmp -s "$TMP/case.s" "$TMP/case.s2"; then
    echo "  FAIL $name (emitter not deterministic)"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi

  # 2c) 汇编 + 链接（cc -O0，与 stage0 -O0 同档）
  t0=$(date +%s%N)
  if ! cc -O0 -o "$TMP/case.bin" "$TMP/case.s" "$RT_O" -lm -lpthread -ldl 2> "$TMP/cc.err"; then
    echo "  FAIL $name (cc: $(head -1 "$TMP/cc.err"))"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  cc_ms=$(( ($(date +%s%N) - t0) / 1000000 ))

  # 2d) 运行 + 与 CPython 逐字节对比（stdout 与退出码）
  t0=$(date +%s%N)
  ( cd "$TMP" && "$TMP/case.bin" > "$TMP/act.txt" 2> "$TMP/act.err" )
  got_rc=$?
  run_ms=$(( ($(date +%s%N) - t0) / 1000000 ))
  python3 "$src" > "$TMP/exp.txt" 2> "$TMP/exp.err"
  ref_rc=$?
  if ! cmp -s "$TMP/act.txt" "$TMP/exp.txt"; then
    echo "  FAIL $name (output differs from CPython):"
    diff -u "$TMP/exp.txt" "$TMP/act.txt" | head -10 | sed 's/^/      /'
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  if [ "$got_rc" != "$ref_rc" ]; then
    echo "  FAIL $name (exit code $got_rc != CPython $ref_rc)"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi

  # 2e) stage0 交叉校验：同一源码 stage0 编译运行也必须等于 CPython（用例本身是合法 pa）
  if [ "${SELFHOST_E2E_STAGE0:-1}" = "1" ]; then
    if ! "$PYADAMAS" build -O0 -o "$TMP/case.ref" "$src" 2> "$TMP/refbuild.err"; then
      echo "  FAIL $name (stage0 rejects this pa source: $(head -1 "$TMP/refbuild.err"))"
      fail=$((fail + 1))
      failed_cases="$failed_cases $name"
      continue
    fi
    ( cd "$TMP" && "$TMP/case.ref" > "$TMP/ref.txt" 2> /dev/null )
    if ! cmp -s "$TMP/ref.txt" "$TMP/exp.txt"; then
      echo "  FAIL $name (stage0 output differs from CPython)"
      fail=$((fail + 1))
      failed_cases="$failed_cases $name"
      continue
    fi
  fi

  printf "%-22s %-6s %8sus %8sus %8sus %7sms %7sms\n" "$name" "OK" "$parse_us" "$lower_us" "$emit_us" "$cc_ms" "$run_ms"
  pass=$((pass + 1))
  tot_parse=$((tot_parse + parse_us))
  tot_lower=$((tot_lower + lower_us))
  tot_emit=$((tot_emit + emit_us))
  tot_cc=$((tot_cc + cc_ms))
  tot_run=$((tot_run + run_ms))
done

# ---- 3) 负例：不受支持的构造必须 fail-closed（exit 2、有 stderr、不产出 .s） ----
neg_pass=0
neg_fail=0
neg_failed=""
NEG_DIR="$ROOT/tests/selfhost/e2e_neg_cases"
if [ -d "$NEG_DIR" ]; then
  for f in "$NEG_DIR"/*.py; do
    name=$(basename "$f")
    rm -f "$TMP/neg.s"
    "$TMP/pa_compiler" "$f" "$TMP/neg.s" 2> "$TMP/neg.err"
    neg_rc=$?
    if [ "$neg_rc" != "2" ]; then
      echo "  FAIL neg $name (exit $neg_rc, expected 2)" >&2
      neg_fail=$((neg_fail + 1))
      neg_failed="$neg_failed $name"
      continue
    fi
    if [ -s "$TMP/neg.s" ]; then
      echo "  FAIL neg $name (produced output asm but reported unsupported)" >&2
      neg_fail=$((neg_fail + 1))
      neg_failed="$neg_failed $name"
      continue
    fi
    if ! grep -q '^pa_compiler: ' "$TMP/neg.err"; then
      echo "  FAIL neg $name (stderr lacks 'pa_compiler: ' prefix)" >&2
      neg_fail=$((neg_fail + 1))
      neg_failed="$neg_failed $name"
      continue
    fi
    neg_pass=$((neg_pass + 1))
  done
fi

echo
echo "selfhost e2e: pass=$pass fail=$fail skip=$skip | neg pass=$neg_pass fail=$neg_fail"
if [ "$neg_fail" != "0" ]; then
  echo "failed negatives:$neg_failed" >&2
  exit 1
fi
if [ "$pass" != "0" ]; then
  echo "stage totals over $pass cases: parse=${tot_parse}us lower=${tot_lower}us emit=${tot_emit}us | cc=${tot_cc}ms run=${tot_run}ms"
fi
if [ "$fail" != "0" ]; then
  echo "failed cases:$failed_cases" >&2
  exit 1
fi
exit 0
