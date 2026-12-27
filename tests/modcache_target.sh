#!/usr/bin/env bash
# tests/modcache_target.sh -- module cache 'target ABI enters the directory key' regression (R67; root cause of T5 multi-lane flakes)
#
# Background (the only failure in the full R66 T5 run, nightly run-20261213-022105):
#   while the suite lane concurrently builds tests/run/stdlib_typing_annotations.py, the link step reports
#     ld: temp_stack: TLS definition in build/lead/rt.o section .tbss.temp_stack
#         mismatches non-TLS reference in build/lead/modcache/typing-v0-.../mod.o
#   in the same window the win64 gate (T5's T0 lane) is compiling the same source with `build --target=win64 -c`:
#   the win64 artifact is COFF with runtime globals accessed as ordinary globals `(%rip)` (non-TLS); the host artifact
#   is ELF with %fs TLS access. The old modcache directory key had no target, so both ABIs wrote the same
#   entry directory: a reader that validated its host manifest in try_cache (still host, passes) and then, before
#   linking, had the writer overwrite mod.o with the other ABI -> the linker read exactly that object.
#
# Fix: fold target into the module cache directory key (src/driver/build_cache.cpp,
#   target_scoped_module_cache, PYADAMAS_INC_TARGET=0 falls back to the old key); the two ABIs'
#   artifacts coexist in separate buckets and never overwrite each other; manifest target field validation stays as double insurance.
#
# Usage:
#   bash tests/modcache_target.sh [pyadamas]            # deterministic regression (~1-2s)
#   bash tests/modcache_target.sh --stress [N] [bin]    # concurrency stress N rounds (default 20, ~3s)
#   PYADAMAS_NO_PROGCACHE is set by the script; caches use an independent temp dir, never build/lead/modcache.
#
# Needs x86_64-w64-mingw32-gcc/-as (same contract as tools/check_win64_target.sh);
# missing -> SKIP (exit 0, does not block).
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
    # (1) host build (cold), producing typing/__entry__ cache entries for the host target.
    host_build "$WORK/h1" "$WORK/h1.err" || { echo "FAIL: 首次宿主构建失败"; head -5 "$WORK/h1.err"; exit 1; }
    MODDIR=$(find "$STORE" -name mod.pya -printf '%h\n' 2>/dev/null | head -1)
    [ -n "$MODDIR" ] || { echo "FAIL: 缓存里找不到非入口模块条目（mod.pya）"; exit 1; }
    MODNAME=$(basename "$MODDIR" | cut -d- -f1 2>/dev/null || true)
    cp "$MODDIR/manifest" "$WORK/host.manifest" 2>/dev/null || { echo "FAIL: 读不到宿主清单"; exit 1; }

    # (2) writer for the other target (the real command shape from the T5 win64 gate).
    win64_build "$WORK/w.o" "$WORK/w.err" || { echo "FAIL: win64 -c 构建失败"; head -5 "$WORK/w.err"; exit 1; }

    # (3) assertion A (the fix itself): the host entry is not overwritten by the other ABI -- mod.o is still ELF.
    if ! file "$MODDIR/mod.o" 2>/dev/null | grep -q 'ELF'; then
        echo "FAIL: win64 构建覆盖了宿主 target 的缓存条目（mod.o 不再是 ELF）："
        file "$MODDIR/mod.o" 2>/dev/null | sed 's/^/  /'
        fail=1
    fi

    # (4) assertion B (semantic consequence): simulate 'the reader already validated the host manifest before the overwrite' --
    #    restore the host manifest then build host: must link successfully (under the old key this reads the other ABI's
    #    mod.o and reports a TLS definition / non-TLS reference conflict).
    cp "$WORK/host.manifest" "$MODDIR/manifest"
    if ! host_build "$WORK/h2" "$WORK/h2.err"; then
        echo "FAIL: 跨 target 构建后宿主重新链接失败（旧键的 TLS 冲突）："
        head -6 "$WORK/h2.err" | sed 's/^/  /'
        fail=1
    fi

    # (5) second form of the same family (R66 second-round T5 evidence csv_quoting.py: OUTPUT DIFF, 13 expected lines
    #    but 1 actual, single rerun PASS). The real win64 gate case dynamic_print_values.py
    #    compiles stdlib typing (win64); host csv_quoting.py also depends on typing via tempfile.
    #    Under the old key host linking **may not report an error** (the two ABIs' TLS symbol sets do not overlap), yet it runs
    #    win64 object code under the SysV convention -> program dies early / segfaults. This pins 'after cross-target concurrency
    #    the host program still produces byte-identical complete output to a cold start'.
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
        # win64 writer: real gate case (a full win64 link may fail for missing rt; module artifacts are already on disk)
        PYADAMAS_CACHE_DIR="$CSVCACHE" "$PA" build --target=win64 "$W64SRC" -o "$WORK/csv/w.exe" > /dev/null 2> "$WORK/csv/w.err" || true
        # restoring the host manifest == the reader completed validation before the overwrite (the worst interleaving of the old key race)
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

# -- --stress: concurrency stress (T5 shape): host build (--rebuild, write then link) x win64 -c --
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
