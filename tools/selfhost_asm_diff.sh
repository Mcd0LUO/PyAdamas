#!/usr/bin/env bash
# tools/selfhost_asm_diff.sh —— 后端自举对拍：pa 写的 asm 发射器 vs stage0 后端（R29）
#
# 用法：bash tools/selfhost_asm_diff.sh [pyadamas] [case_dir]
#   默认 pyadamas=build/lead/pyadamas，case_dir=tests/selfhost/asm_cases
#
# 对每个用例：
#   1) stage0 `ir -O0` 生成 IR 文本（含 R29 的『 ; <ty> @<line>』行号注解）；
#   2) selfhost/asm.py（pa 源码，stage0 编译）吃 IR 文本，发射 asm；
#   3) 与 stage0 `asm -O0` 逐字节 diff；
#   4) GNU as --64 独立汇编（语法/符号层面校验）；
#   5) 同一 IR 发射两次 md5 相同（发射器确定性）；
#   6) `build -O0` 出的可执行文件 stdout = CPython3 的 stdout（运行等价）。
#
# 子集契约（见 docs/arch/69-selfhost-asm.md §5）：
#   * 只对 -O0；
#   * 发射器建模的是 stage0 在下列『简化开关』下的 -O0 发射路径（脚本内固定 export）：
#     PYADAMAS_NO_RA=1（命名槽按热度提升，不做线性扫描）
#     PYADAMAS_FWD_TEMP=0 / PYADAMAS_SLOT_FWD=0 / PYADAMAS_FWD_GLOBAL=0
#     PYADAMAS_CALL_LEA=0 / PYADAMAS_INT_TESTFUSE=0 / PYADAMAS_STG_FWD=0
#     PYADAMAS_LEN_CMP=0 / PYADAMAS_IDX_FAST=0 / PYADAMAS_RA_SLOTALIAS=0
#   * stage0 必须包含 R29 的 IR 行号 dump（src/ir/ir.cpp dump_ir）；旧 stage0 直接报错。
#
# 退出码：全部用例逐字节一致且运行等价 = 0；任一失败 = 1；stage0 不满足契约 = 2。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${1:-$ROOT/build/lead/pyadamas}
CASE_DIR=${2:-$ROOT/tests/selfhost/asm_cases}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-asm-diff.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

if [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_asm_diff: stage0 compiler not found: $PYADAMAS" >&2
  exit 2
fi

# ── 子集契约：固定简化开关（ref 与 pa 发射器消费同一份 IR，开关只影响 ref 的 -O0 形态）──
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

# ── 契约自检：stage0 的 IR dump 必须带源行号 ──
PROBE=$CASE_DIR/params_add.py
if [ ! -f "$PROBE" ]; then PROBE=$(ls "$CASE_DIR"/*.py 2>/dev/null | head -1); fi
if [ -z "${PROBE:-}" ] || [ ! -f "$PROBE" ]; then
  echo "selfhost_asm_diff: no probe case under $CASE_DIR" >&2
  exit 2
fi
if ! "$PYADAMAS" ir -O0 "$PROBE" 2>/dev/null | grep -q '  ; @'; then
  echo "selfhost_asm_diff: stage0 的 IR dump 没有行号注解（'  ; @N'）。" >&2
  echo "  本脚本要求 R29 版 stage0（src/ir/ir.cpp dump_ir 的行号改动）；" >&2
  echo "  请重建 stage0（例如私有构建目录 build/asm2）后重跑。" >&2
  exit 2
fi

echo "[build] pa asm emitter: selfhost/asm.py"
"$PYADAMAS" build -O1 -o "$TMP/pa_asm" "$ROOT/selfhost/asm.py" || {
  echo "selfhost_asm_diff: pa emitter build failed" >&2
  exit 1
}

pass=0
fail=0
rpass=0
rskip=0
failed_cases=""
total_lines=0

shopt -s nullglob
for f in "$CASE_DIR"/*.py; do
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  name=$(basename "$f" .py)
  if ! "$PYADAMAS" ir -O0 "$src" > "$TMP/case.ir" 2> "$TMP/ir.err"; then
    echo "  SKIP $name (stage0 ir failed)"
    continue
  fi
  if ! "$TMP/pa_asm" "$TMP/case.ir" "$src" > "$TMP/case.mine" 2> "$TMP/emit.err"; then
    echo "  FAIL $name (pa emitter: $(head -1 "$TMP/emit.err"))"
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  if ! "$PYADAMAS" asm -O0 "$src" > "$TMP/case.ref" 2> "$TMP/asm.err"; then
    echo "  SKIP $name (stage0 asm failed)"
    continue
  fi
  if ! diff -q "$TMP/case.ref" "$TMP/case.mine" > /dev/null; then
    echo "  FAIL $name (asm differs: $(diff "$TMP/case.ref" "$TMP/case.mine" | grep -c '^[<>]') diff lines)"
    diff "$TMP/case.ref" "$TMP/case.mine" | head -8 | sed 's/^/      /'
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  # 独立语法校验：pa 发射的 asm 必须能被 GNU as 汇编
  if command -v as > /dev/null 2>&1; then
    if ! as --64 -o "$TMP/case.o" "$TMP/case.mine" 2> "$TMP/as.err"; then
      echo "  FAIL $name (gnu as rejects emitted asm: $(head -1 "$TMP/as.err"))"
      fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
    fi
  fi
  # 确定性：同一输入发射两次必须逐字节相同
  "$TMP/pa_asm" "$TMP/case.ir" "$src" > "$TMP/case.mine2" 2>/dev/null
  if ! cmp -s "$TMP/case.mine" "$TMP/case.mine2"; then
    echo "  FAIL $name (emitter not deterministic)"
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  nl=$(wc -l < "$TMP/case.mine")
  total_lines=$((total_lines + nl))
  # 运行等价：stage0 build -O0 的 stdout 必须与 CPython 逐字节一致
  run_ok="-"
  if command -v python3 > /dev/null 2>&1; then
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
  echo "  OK   $name ($nl asm lines, byte-identical, $run_ok)"
  pass=$((pass + 1))
done

echo
echo "selfhost asm diff: pass=$pass fail=$fail runtime_ok=$rpass runtime_skip=$rskip total_asm_lines=$total_lines"
if [ "$fail" != "0" ]; then
  echo "failed cases:$failed_cases" >&2
  exit 1
fi
exit 0
