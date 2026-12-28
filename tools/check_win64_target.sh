#!/usr/bin/env bash
# Win64 target check: COFF asm/object emission, PE32+ link, optional Wine run, missing-runtime error.
# Skips with exit 0 if x86_64-w64-mingw32-gcc/as are unavailable.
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

# 1) asm mode: COFF syntax + mingw as
ASM_CASES="scalar_ops_strings.py list_tuple_unpack.py class_vtable_polymorphism.py closure_capture_nonlocal.py suspend_in_subexpressions.py stdlib_typing_annotations.py vthread_green_threads.py net_basic.py"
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

# 2) build -c: COFF object compilation
BUILD_CASES="list_tuple_unpack.py stdlib_typing_annotations.py net_vthread.py"
build_n=0
for c in $BUILD_CASES; do
    src=$ROOT/tests/run/$c
    if ! "$BIN" build --target=win64 -c "$src" -o "$TMP/$c.o" >/dev/null 2>"$TMP/b.err"; then
        echo "FAIL: build --target=win64 -c $c"; tail -5 "$TMP/b.err"; exit 1
    fi
    file "$TMP/$c.o" | grep -q 'COFF' || { echo "FAIL: $c 对象不是 COFF"; exit 1; }
    build_n=$((build_n + 1))
done

# 3) link: PE32+ .exe
if ! "$BIN" build --target=win64 "$ROOT/tests/run/scalar_ops_strings.py" -o "$TMP/hello.exe" >/dev/null 2>"$TMP/l.err"; then
    echo "FAIL: win64 链接失败"; tail -8 "$TMP/l.err"; exit 1
fi
file "$TMP/hello.exe" | grep -q 'PE32+' || { echo "FAIL: 链接产物不是 PE32+"; file "$TMP/hello.exe"; exit 1; }

# 4) Wine run: compare stdout byte-for-byte against expect block
RUN_CASES="scalar_ops_strings.py control_flow_basics.py string_concat_compare.py annotation_float_coerce.py refcount_string_field.py dict_set_literals.py exception_flow_basics.py builtins_common_edges.py fstring_format_specs.py sequence_index_edges.py json_dumps_loads_options.py bytes_literals_methods.py"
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

# 5) missing runtime object must fail link explicitly
if PYADAMAS_WIN64_RT="$TMP/nonexistent.o" "$BIN" build --target=win64 "$ROOT/tests/run/scalar_ops_strings.py" -o "$TMP/x.exe" >"$TMP/l2.out" 2>"$TMP/l2.err"; then
    echo "FAIL: 缺运行期对象时链接本应失败，却返回 0"; exit 1
fi
grep -Fq "missing Win64 runtime object (missing runtime object): $TMP/nonexistent.o" "$TMP/l2.err" || { echo "FAIL: 缺运行期时报错信息不明确"; head -3 "$TMP/l2.err"; exit 1; }

echo "win64 可用性：asm $asm_n 例 + build -c $build_n 例（COFF）+ 链接 PE32+（全运行期）+ wine 实跑 $run_n 例（输出逐字节一致）"
