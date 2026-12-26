#!/usr/bin/env bash
# tests/modcache_target.sh —— 模块缓存「目标 ABI 进目录键」回归（R67；T5 多 lane flake 根因）
#
# 背景（R66 完整 T5 实跑唯一失败项，nightly run-20261213-022105）：
#   suite lane 并发构建 tests/run/stdlib_typing_annotations.py 时，链接期报
#     ld: temp_stack: TLS definition in build/lead/rt.o section .tbss.temp_stack
#         mismatches non-TLS reference in build/lead/modcache/typing-v0-.../mod.o
#   同一窗口里 win64 闸门（T5 的 T0 lane）正用 `build --target=win64 -c` 编同一份
#   源码：win64 产物是 COFF、运行时全局按普通全局 `(%rip)` 非 TLS 访问；宿主产物
#   是 ELF、按 %fs TLS 访问。旧 modcache 目录键不含 target，两个 ABI 写同一个
#   条目目录：读者在 try_cache 校验（清单还是宿主的，通过）之后、链接之前，被
#   写者用另一 ABI 的 mod.o 覆盖 -> 链接器恰好读到那份对象。
#
# 修法：target 折进模块缓存目录键（src/driver/build_cache.cpp，
#   target_scoped_module_cache，PYADAMAS_INC_TARGET=0 回退旧键），两个 ABI 的
#   产物分桶共存、互不覆盖；manifest 的 target 字段校验保留作双保险。
#
# 用法：
#   bash tests/modcache_target.sh [pyadamas]            # 确定性回归（约 1-2s）
#   bash tests/modcache_target.sh --stress [N] [bin]    # 并发压力 N 轮（默认 20，约 3s）
#   PYADAMAS_NO_PROGCACHE 由脚本自己设置；缓存用独立临时目录，不碰 build/lead/modcache。
#
# 需要 x86_64-w64-mingw32-gcc/-as（同 tools/check_win64_target.sh 的口径）；
# 缺失时 SKIP（exit 0，不阻塞）。
set -u

SELF=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$SELF/.." && pwd)
case "${1:-}" in
    --stress) MODE=stress; shift; N=${1:-20}; case "$N" in ''|*[!0-9]*) echo "N 必须是正整数" >&2; exit 2;; esac; shift || true ;;
    *) MODE=det; N=0 ;;
esac
PA=${1:-$ROOT/build/lead/pyadamas}
[ -x "$PA" ] || { echo "modcache_target: 找不到可执行文件 $PA" >&2; exit 2; }
AS=${PYADAMAS_WIN64_AS:-x86_64-w64-mingw32-as}
CROSS=${PYADAMAS_CROSS_CC:-x86_64-w64-mingw32-gcc}
if ! command -v "$AS" >/dev/null 2>&1 || ! command -v "$CROSS" >/dev/null 2>&1; then
    echo "SKIP: 缺少 $AS / $CROSS（Win64 交叉工具链）；本回归只在有 win64 工具链的机器上跑"
    exit 0
fi

WORK=$(mktemp -d "${TMPDIR:-/tmp}/modcache_target.XXXXXX") || exit 2
trap 'rm -rf "$WORK"' EXIT
STORE="$WORK/store"
export PYADAMAS_CACHE_DIR="$STORE"
export PYADAMAS_NO_PROGCACHE=1
SRC="$ROOT/tests/run/stdlib_typing_annotations.py"
[ -f "$SRC" ] || { echo "modcache_target: 缺用例 $SRC" >&2; exit 2; }

fail=0

host_build() { # host_build <out> <log>
    "$PA" build "$SRC" -o "$1" > /dev/null 2> "$2"
}
win64_build() { # win64_build <obj> <log>
    "$PA" build --target=win64 -c "$SRC" -o "$1" > /dev/null 2> "$2"
}

if [ "$MODE" = det ]; then
    # ① 宿主构建（冷），产出宿主 target 的 typing/__entry__ 缓存条目。
    host_build "$WORK/h1" "$WORK/h1.err" || { echo "FAIL: 首次宿主构建失败"; head -5 "$WORK/h1.err"; exit 1; }
    MODDIR=$(find "$STORE" -name mod.pya -printf '%h\n' 2>/dev/null | head -1)
    [ -n "$MODDIR" ] || { echo "FAIL: 缓存里找不到非入口模块条目（mod.pya）"; exit 1; }
    MODNAME=$(basename "$MODDIR" | cut -d- -f1 2>/dev/null || true)
    cp "$MODDIR/manifest" "$WORK/host.manifest" 2>/dev/null || { echo "FAIL: 读不到宿主清单"; exit 1; }

    # ② 另一 target 的写者（T5 里 win64 闸门的真实命令形态）。
    win64_build "$WORK/w.o" "$WORK/w.err" || { echo "FAIL: win64 -c 构建失败"; head -5 "$WORK/w.err"; exit 1; }

    # ③ 断言 A（修复本体）：宿主条目没被另一 ABI 覆盖 —— mod.o 仍是 ELF。
    if ! file "$MODDIR/mod.o" 2>/dev/null | grep -q 'ELF'; then
        echo "FAIL: win64 构建覆盖了宿主 target 的缓存条目（mod.o 不再是 ELF）："
        file "$MODDIR/mod.o" 2>/dev/null | sed 's/^/  /'
        fail=1
    fi

    # ④ 断言 B（语义后果）：模拟「读者在覆盖发生前已校验过宿主清单」——
    #    还原宿主清单后再宿主构建，必须成功链接（旧键下这里会读到另一 ABI
    #    的 mod.o，报 TLS definition / non-TLS reference 冲突）。
    cp "$WORK/host.manifest" "$MODDIR/manifest"
    if ! host_build "$WORK/h2" "$WORK/h2.err"; then
        echo "FAIL: 跨 target 构建后宿主重新链接失败（旧键的 TLS 冲突）："
        head -6 "$WORK/h2.err" | sed 's/^/  /'
        fail=1
    fi

    # ⑤ 同族第二形态（R66 第二轮 T5 证据 csv_quoting.py：OUTPUT DIFF，期望 13 行
    #    实际 1 行、单例复跑 PASS）。win64 闸门的真实用例 dynamic_print_values.py
    #    会编 stdlib typing（win64）；宿主 csv_quoting.py 经 tempfile 也依赖 typing。
    #    旧键下宿主链接**可能不报错**（两 ABI 的 TLS 符号集不重叠），却把 win64
    #    目标码按 SysV 约定执行 -> 程序早死/段错误。这里钉住「跨 target 并发后
    #    宿主程序仍能跑出与冷启动逐字节相同的完整输出」。
    CSVCACHE="$WORK/csv-store"
    CSVSRC="$ROOT/tests/run/csv_quoting.py"
    W64SRC="$ROOT/tests/run/dynamic_print_values.py"
    mkdir -p "$WORK/csv"
    if [ -f "$CSVSRC" ] && [ -f "$W64SRC" ]; then
        PYADAMAS_CACHE_DIR="$CSVCACHE" "$PA" build "$CSVSRC" -o "$WORK/csv/h1" > /dev/null 2> "$WORK/csv/b1.err" || { echo "FAIL: csv 冷构建失败"; head -4 "$WORK/csv/b1.err"; fail=1; }
        "$WORK/csv/h1" > "$WORK/csv/o1" 2>&1 || { echo "FAIL: csv 冷构建产物运行失败"; fail=1; }
        mkdir -p "$WORK/csv/manifests"; : > "$WORK/csv/map"
        j=0
        while IFS= read -r m; do
            j=$((j+1)); cp "$m" "$WORK/csv/manifests/m$j"; printf '%s\n' "$m" >> "$WORK/csv/map"
        done < <(find "$CSVCACHE" -name manifest)
        # win64 写者：真实闸门用例（全链 win64 链接可能缺 rt 而失败，模块产物已落盘）
        PYADAMAS_CACHE_DIR="$CSVCACHE" "$PA" build --target=win64 "$W64SRC" -o "$WORK/csv/w.exe" > /dev/null 2> "$WORK/csv/w.err" || true
        # 还原宿主清单 == 读者在覆盖发生前已完成校验（旧键竞态的最坏时序）
        k=0
        while IFS= read -r m; do
            k=$((k+1)); [ -f "$WORK/csv/manifests/m$k" ] && cp "$WORK/csv/manifests/m$k" "$m"
        done < "$WORK/csv/map"
        if ! PYADAMAS_CACHE_DIR="$CSVCACHE" "$PA" build "$CSVSRC" -o "$WORK/csv/h2" > /dev/null 2> "$WORK/csv/b2.err"; then
            echo "FAIL: csv 跨 target 并发后宿主重建失败："; head -4 "$WORK/csv/b2.err" | sed 's/^/  /'; fail=1
        else
            "$WORK/csv/h2" > "$WORK/csv/o2" 2>&1 || { echo "FAIL: csv 跨 target 并发后宿主程序崩溃（旧键会链入另一 ABI 的目标码）"; fail=1; }
            if ! diff -q "$WORK/csv/o1" "$WORK/csv/o2" > /dev/null 2>&1; then
                echo "FAIL: csv 跨 target 并发后宿主输出与冷启动不同："; diff "$WORK/csv/o1" "$WORK/csv/o2" | head -6 | sed 's/^/  /'; fail=1
            fi
        fi
    fi

    if [ "$fail" -eq 0 ]; then
        echo "modcache_target ok（宿主/win64 产物分桶共存，跨 target 不覆盖；链接期 TLS 冲突与 csv 静默 ABI 崩溃两种形态均守住；$MODNAME）"
    else
        echo "modcache_target FAILED"
        exit 1
    fi
    exit 0
fi

# ── --stress：并发压力（T5 形态）：宿主构建（--rebuild，写完即链接）x win64 -c ──
READERS=4
host_build "$WORK/prime" "$WORK/prime.err" || { echo "FAIL: prime 构建失败"; head -5 "$WORK/prime.err"; exit 1; }
writer() { local i; for i in $(seq 1 "$N"); do win64_build "$WORK/w$1-$i.o" "$WORK/w$1-$i.err" || echo "writer $1/$i" >> "$WORK/writer.err"; done; }
reader() {
    local i
    for i in $(seq 1 "$N"); do
        if ! "$PA" build --rebuild "$SRC" -o "$WORK/h$1-$i" > /dev/null 2> "$WORK/h$1-$i.err"; then
            echo "reader=$1 iter=$i" >> "$WORK/fails.txt"
            cp "$WORK/h$1-$i.err" "$WORK/fail-r$1-i$i.err" 2>/dev/null || true
        fi
    done
}
: > "$WORK/fails.txt"
for r in $(seq 1 "$READERS"); do reader "$r" & done
writer w &
wait
nf=$(wc -l < "$WORK/fails.txt" 2>/dev/null | tr -d " ")
[ -n "$nf" ] || nf=0
echo "modcache_target stress: rounds=$N readers=$READERS host_builds=$((N*READERS)) win64_builds=$N failures=$nf"
if [ "$nf" -gt 0 ]; then
    echo "FAIL: 并发下宿主链接失败 $nf 次（旧键跨 target 覆盖），首例："
    f=$(ls "$WORK"/fail-*.err 2>/dev/null | head -1)
    [ -n "$f" ] && head -6 "$f" | sed 's/^/  /'
    echo "modcache_target FAILED"
    exit 1
fi
echo "modcache_target ok（$((N*READERS)) 次宿主构建 x $N 次 win64 构建，0 失败）"
