#!/usr/bin/env bash
# check_win64_target.sh —— Win64 目标可用性回归（0.739：asm/COFF + 链接 + Wine 运行）
#
# 检查：
#   1) asm --target=win64 经 mingw as 汇编成 COFF；
#   2) build --target=win64 -c 产 COFF 对象；
#   3) build --target=win64 链接出 PE32+ .exe（全运行期静态库；缺库时回退 rt_win_min）；
#   4) 有 wine 时运行基础用例及文本 I/O、日期与动态值回归，stdout 与 `# --- expect ---` 逐字节比对；
#   5) 缺运行期对象时链接必须明确报错（不能静默产 ELF）。
# 需要 x86_64-w64-mingw32-gcc/-as；缺失时 SKIP（exit 0，不阻塞本机闸门）。
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT" || exit 2
BIN=${PYADAMAS_BIN:-$ROOT/build/native/pyadamas}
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

# 1) asm 模式：COFF 语法 + mingw as 可汇编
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

# 3) 链接：PE32+ .exe
if ! "$BIN" build --target=win64 "$ROOT/tests/run/01_basics.py" -o "$TMP/hello.exe" >/dev/null 2>"$TMP/l.err"; then
    echo "FAIL: win64 链接失败"; tail -8 "$TMP/l.err"; exit 1
fi
file "$TMP/hello.exe" | grep -q 'PE32+' || { echo "FAIL: 链接产物不是 PE32+"; file "$TMP/hello.exe"; exit 1; }

# 4) Wine 实跑：stdout 与 expect 段逐字节比对（无 wine 则跳过运行，只验证链接）
RUN_CASES="01_basics.py 02_control.py 05_strings.py 07_coerce.py 10_rc.py 14_dict.py 22_exception.py 33_builtins.py 36_fstring.py 43_indexing.py 53_json.py 63_bytes.py"
RUN_CASES+=" file_position_unicode.py time_parse_fields.py dynamic_print_values.py"
run_n=0
if command -v wine >/dev/null 2>&1; then
    for c in $RUN_CASES; do
        src=$ROOT/tests/run/$c
        exe=$TMP/${c%.py}.exe
        if ! "$BIN" build --target=win64 "$src" -o "$exe" >/dev/null 2>"$TMP/r.err"; then
            echo "FAIL: win64 构建 $c"; tail -5 "$TMP/r.err"; exit 1
        fi
        sed -n '/^# --- expect ---$/,$p' "$src" | tail -n +2 | sed 's/^# //' > "$TMP/${c%.py}.exp"
        if ! (cd "$TMP" && WINEDEBUG=-all wine "$exe") > "$TMP/${c%.py}.out" 2>/dev/null; then
            echo "FAIL: wine 运行 $c 失败"; exit 1
        fi
        if ! diff -q "$TMP/${c%.py}.exp" "$TMP/${c%.py}.out" >/dev/null; then
            echo "FAIL: $c wine 输出与 expect 不一致"; diff "$TMP/${c%.py}.exp" "$TMP/${c%.py}.out" | head -8; exit 1
        fi
        run_n=$((run_n + 1))
    done
else
    echo "note: 没有 wine，跳过 Windows 可执行文件实跑"
fi

# 5) 缺运行期对象：链接必须明确报错
if PYADAMAS_WIN64_RT="$TMP/nonexistent.o" "$BIN" build --target=win64 "$ROOT/tests/run/01_basics.py" -o "$TMP/x.exe" >"$TMP/l2.out" 2>"$TMP/l2.err"; then
    echo "FAIL: 缺运行期对象时链接本应失败，却返回 0"; exit 1
fi
grep -q "缺少 Win64 运行期对象" "$TMP/l2.err" || { echo "FAIL: 缺运行期时报错信息不明确"; head -3 "$TMP/l2.err"; exit 1; }

echo "win64 可用性：asm $asm_n 例 + build -c $build_n 例（COFF）+ 链接 PE32+（全运行期）+ wine 实跑 $run_n 例（输出逐字节一致）"
