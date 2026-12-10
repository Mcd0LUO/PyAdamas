#!/usr/bin/env bash
# tools/selfhost_asm_diff.sh —— 后端自举原型对拍：pa 写的 asm 发射器 vs stage0 后端
#
# 用法：bash tools/selfhost_asm_diff.sh [pyadamas] [case_glob]
#   默认 pyadamas=build/lead/pyadamas，case=tests/selfhost/asm_cases/*.py
#
# 对每个用例：
#   1) stage0 `ir -O0` 生成 IR 文本（绝对路径，保证 asm 里的路径稳定）；
#   2) selfhost/asm.py（pa 源码，stage0 编译）吃 IR 文本，发射 asm；
#   3) 与 stage0 `asm -O0` 逐字节 diff；
#   4) 用 GNU as 汇编 pa 发射的 asm（语法/符号层面的独立校验）；
#   5) 同一 IR 发射两次，md5 相同（发射器确定性）。
#
# 退出码：全部用例逐字节一致 = 0；任一失败 = 1。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${1:-$ROOT/build/lead/pyadamas}
CASE_GLOB=${2:-$ROOT/tests/selfhost/asm_cases/*.py}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-asm-diff.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

if [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_asm_diff: stage0 compiler not found: $PYADAMAS" >&2
  exit 2
fi

echo "[build] pa asm emitter: selfhost/asm.py"
"$PYADAMAS" build -O1 -o "$TMP/pa_asm" "$ROOT/selfhost/asm.py" || {
  echo "selfhost_asm_diff: pa emitter build failed" >&2
  exit 1
}

pass=0
fail=0
skip=0
failed_cases=""

shopt -s nullglob
for f in $CASE_GLOB; do
  # 绝对路径：stage0 的 `ir`/`asm` 都会把源路径规范成绝对路径写进 asm（.Ldbfile/.file/字符串表）。
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  name=$(basename "$f")
  if ! "$PYADAMAS" ir -O0 "$src" > "$TMP/case.ir" 2> "$TMP/ir.err"; then
    echo "  SKIP $name (stage0 ir failed)"
    skip=$((skip + 1))
    continue
  fi
  if ! "$TMP/pa_asm" "$TMP/case.ir" "$src" > "$TMP/case.mine" 2> "$TMP/emit.err"; then
    echo "  FAIL $name (pa emitter: $(head -1 "$TMP/emit.err"))"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  "$PYADAMAS" asm -O0 "$src" > "$TMP/case.ref" 2> "$TMP/asm.err" || {
    echo "  SKIP $name (stage0 asm failed)"
    skip=$((skip + 1))
    continue
  }
  if ! diff -q "$TMP/case.ref" "$TMP/case.mine" > /dev/null; then
    echo "  FAIL $name (asm differs: $(diff "$TMP/case.ref" "$TMP/case.mine" | grep -c '^[<>]') diff lines)"
    diff "$TMP/case.ref" "$TMP/case.mine" | head -12 | sed 's/^/      /'
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  # 独立语法校验：pa 发射的 asm 必须能被 GNU as 汇编
  if command -v as > /dev/null 2>&1; then
    if ! as --64 -o "$TMP/case.o" "$TMP/case.mine" 2> "$TMP/as.err"; then
      echo "  FAIL $name (gnu as rejects emitted asm: $(head -1 "$TMP/as.err"))"
      fail=$((fail + 1))
      failed_cases="$failed_cases $name"
      continue
    fi
  fi
  # 确定性：同一输入发射两次必须逐字节相同
  "$TMP/pa_asm" "$TMP/case.ir" "$src" > "$TMP/case.mine2" 2>/dev/null
  if ! cmp -s "$TMP/case.mine" "$TMP/case.mine2"; then
    echo "  FAIL $name (emitter not deterministic)"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  echo "  OK   $name ($(wc -l < "$TMP/case.mine") asm lines, byte-identical)"
  pass=$((pass + 1))
done

echo
echo "selfhost asm diff: pass=$pass fail=$fail skip=$skip"
if [ "$fail" != "0" ]; then
  echo "failed cases:$failed_cases" >&2
  exit 1
fi
exit 0