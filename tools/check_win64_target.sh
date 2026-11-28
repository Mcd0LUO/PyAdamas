#!/usr/bin/env bash
# check_win64_target.sh —— Win64 目标可用性（对象级）回归（0.738）
#
# 范围：--target=win64 的 asm 能直接被 mingw as 汇编成 COFF、build -c 走
# 交叉 gcc 产出 COFF 对象、链接被明确拒绝（不能静默产出 ELF）。
# 需要 x86_64-w64-mingw32-as / -gcc；缺失时 SKIP（exit 0，不阻塞本机闸门）。
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT" || exit 2
BIN=${PYADAMAS_BIN:-$ROOT/build/lead/pyadamas}
AS=${PYADAMAS_WIN64_AS:-x86_64-w64-mingw32-as}
CROSS=${PYADAMAS_CROSS_CC:-x86_64-w64-mingw32-gcc}
if ! command -v "$AS" >/dev/null 2>&1; then
    echo "SKIP: 找不到 $AS（Win64 交叉汇编器）"
    exit 0
fi
if ! command -v "$CROSS" >/dev/null 2>&1; then
    echo "SKIP: 找不到 $CROSS（Win64 交叉 gcc；可设 PYADAMAS_CROSS_CC）"
    exit 0
fi
TMP=$(mktemp -d /tmp/pa-win64-check.XXXXXX) || exit 2
trap 'rm -rf "$TMP"' EXIT

# 1) asm 模式：COFF 语法 + mingw as 可汇编（覆盖类/闭包/异常/生成器/标准库/vthread/net）
ASM_CASES="01_basics.py 04_containers.py 09_class.py 11_closure.py 118_suspend_expr.py 163_stdlib_typing.py 220_vthread.py net_basic.py"
asm_n=0
for c in $ASM_CASES; do
    src=$ROOT/tests/run/$c
    [ -f "$src" ] || { echo "FAIL: 缺用例 $c"; exit 1; }
    if ! "$BIN" asm --target=win64 "$src" > "$TMP/x.s" 2>"$TMP/x.err"; then
        echo "FAIL: asm --target=win64 $c"; head -5 "$TMP/x.err"; exit 1
    fi
    if ! "$AS" -o "$TMP/x.o" "$TMP/x.s" 2>"$TMP/as.err"; then
        echo "FAIL: mingw as 拒绝 $c"; head -5 "$TMP/as.err"; exit 1
    fi
    file "$TMP/x.o" | grep -q 'COFF' || { echo "FAIL: $c 产物不是 COFF"; exit 1; }
    asm_n=$((asm_n + 1))
done

# 2) build -c：交叉汇编产 COFF 对象（含多模块 stdlib / net 模块）
BUILD_CASES="04_containers.py 163_stdlib_typing.py net_vthread.py"
build_n=0
for c in $BUILD_CASES; do
    src=$ROOT/tests/run/$c
    if ! "$BIN" build --target=win64 -c "$src" -o "$TMP/$c.o" >/dev/null 2>"$TMP/b.err"; then
        echo "FAIL: build --target=win64 -c $c"; tail -5 "$TMP/b.err"; exit 1
    fi
    file "$TMP/$c.o" | grep -q 'COFF' || { echo "FAIL: $c 对象不是 COFF"; exit 1; }
    build_n=$((build_n + 1))
done

# 3) 链接必须被明确拒绝（不能悄悄用宿主 ELF 链接器产出假可执行文件）
if "$BIN" build --target=win64 "$ROOT/tests/run/01_basics.py" -o "$TMP/x.exe" >"$TMP/l.out" 2>"$TMP/l.err"; then
    echo "FAIL: win64 链接本应被拒绝，却返回 0"; exit 1
fi
grep -q "只支持 -c/--compile-only" "$TMP/l.err" || { echo "FAIL: 链接拒绝信息不明确"; head -3 "$TMP/l.err"; exit 1; }

echo "win64 对象级可用：asm $asm_n 例 + build -c $build_n 例（COFF），链接按预期拒绝"
