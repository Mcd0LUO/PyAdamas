#!/usr/bin/env bash
# tools/selfhost_l5_accept.sh -- L5 接受语料回归（pa_compiler canonical 必须接受 + 运行等价）
#
# 背景：canonical 逐字节语料（tests/selfhost/asm_cases）只收「pa 产物与 stage0 -O0
# 逐字节」的用例；@dataclass 展开在 stage0 还带 lang_gaps / typecheck-expand 机制
# （__repr__/__eq__/pa_method_register/import.module），pa 只建模构造语义（__init__），
# 产物必然不同 → 不能进 asm_cases。本 harness 只卡「pc canonical 接受 + 链接运行与
# CPython 逐字节一致」，用来在 L5 缺口逐项修复时防止已支持形态回退。
#
# 用法：bash tools/selfhost_l5_accept.sh [pyadamas] [case_dir]
#   默认 pyadamas=build/lead/pyadamas、case_dir=tests/selfhost/l5_accept_cases
# 退出码：0 = 全部接受且运行等价；1 = 有用例失败；2 = 环境问题（stage0/rt.o 缺失、
#         pa_compiler 构建失败）。
# 说明：不构建 C++ 编译器；pa_compiler 由 stage0 现场构建（拼接顺序契约同
#       tools/selfhost_asm_diff.sh）；产物全部写 mktemp 目录。
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${1:-$ROOT/build/lead/pyadamas}
CASE_DIR=${2:-$ROOT/tests/selfhost/l5_accept_cases}
if [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_l5_accept: stage0 compiler not found: $PYADAMAS" >&2
  exit 2
fi
if [ ! -d "$CASE_DIR" ]; then
  echo "selfhost_l5_accept: case dir not found: $CASE_DIR" >&2
  exit 2
fi
RT_O=$(dirname "$PYADAMAS")/rt.o
if [ ! -f "$RT_O" ]; then
  echo "selfhost_l5_accept: rt.o not found next to stage0: $RT_O" >&2
  exit 2
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-l5-accept.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

echo "[build] pa_compiler = parser + asm{_parse,_analysis,_emit,} + lower{_base,_expr,_stmt} + pa_compiler"
{
  awk '/^def main\(\) -> int:$/{exit} {print}' "$ROOT/selfhost/parser.py"
  cat "$ROOT/selfhost/asm_parse.py" "$ROOT/selfhost/asm_analysis.py" "$ROOT/selfhost/asm_emit.py"
  awk '/^def main\(\) -> int:$/{exit} {print}' "$ROOT/selfhost/asm.py"
  cat "$ROOT/selfhost/lower_base.py" "$ROOT/selfhost/lower_expr.py" "$ROOT/selfhost/lower_stmt.py"
  cat "$ROOT/selfhost/pa_compiler.py"
} > "$TMP/pa_compiler_src.py"
if ! "$PYADAMAS" build -O2 -o "$TMP/pa_compiler" "$TMP/pa_compiler_src.py" 2> "$TMP/build.err"; then
  echo "selfhost_l5_accept: pa_compiler build failed" >&2
  head -10 "$TMP/build.err" >&2
  exit 2
fi

pass=0
fail=0
failed_cases=""
shopt -s nullglob
for f in "$CASE_DIR"/*.py; do
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  name=$(basename "$f" .py)
  # 1) pa_compiler canonical 必须接受。
  if ! "$TMP/pa_compiler" "$src" "$TMP/$name.s" --mode=canonical 2> "$TMP/$name.err"; then
    echo "  FAIL $name (canonical rejected: $(head -1 "$TMP/$name.err"))"
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  # 2) 产物必须可链接、运行 stdout 与 CPython 逐字节一致（语义正确性）。
  if ! command -v cc > /dev/null 2>&1 || ! command -v python3 > /dev/null 2>&1; then
    echo "  OK   $name (canonical accepted; cc/python3 缺失，跳过运行)"
    pass=$((pass + 1)); continue
  fi
  if ! cc -O0 -o "$TMP/$name.bin" "$TMP/$name.s" "$RT_O" -lm -lpthread -ldl 2> "$TMP/$name.cc"; then
    echo "  FAIL $name (link failed: $(head -1 "$TMP/$name.cc"))"
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  ( cd "$(dirname "$src")" && "$TMP/$name.bin" > "$TMP/$name.pa.out" 2>&1 )
  ( cd "$(dirname "$src")" && python3 "$src" > "$TMP/$name.py.out" 2>&1 )
  if ! cmp -s "$TMP/$name.pa.out" "$TMP/$name.py.out"; then
    echo "  FAIL $name (runtime stdout != CPython)"
    diff "$TMP/$name.py.out" "$TMP/$name.pa.out" | head -6 | sed 's/^/      /'
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  echo "  OK   $name (canonical accepted, run-ok)"
  pass=$((pass + 1))
done

echo
echo "selfhost l5 accept: pass=$pass fail=$fail"
if [ "$fail" != "0" ]; then
  echo "failed cases:$failed_cases" >&2
  exit 1
fi
exit 0
