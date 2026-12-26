#!/usr/bin/env bash
# run_demo.sh -- prove PYADAMAS_CANARY / PYADAMAS_GUARD really catch heap out-of-bounds writes.
#
# Usage: bash tests/memdebug/run_demo.sh [pyadamas binary]
# Defaults to build/native/pyadamas. Three parts:
#   1) both switches off: out-of-bounds write silently passes -- a blind spot (no assertion, demo only);
#   2) PYADAMAS_CANARY=1: canary check fails on free -> panic;
#   3) PYADAMAS_GUARD=1: out-of-bounds write hits the PROT_NONE page -> immediate SIGSEGV.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PY=${1:-${PYADAMAS_BIN:-$ROOT/build/native/pyadamas}}
DEMO="$ROOT/tests/memdebug/demo.py"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if [ ! -x "$PY" ]; then
    echo "找不到 pyadamas 可执行文件：$PY" >&2
    exit 2
fi

# The debug allocator runtime (rt_allocdbg.o) is no longer in the default build; both demo
# switches link it, so build it on demand when missing (build dir = compiler's directory).
BUILD_DIR=$(cd "$(dirname "$PY")" 2>/dev/null && pwd) || BUILD_DIR=""
if [ -n "$BUILD_DIR" ] && [ -f "$BUILD_DIR/CMakeCache.txt" ] && [ ! -f "$BUILD_DIR/rt_allocdbg.o" ]; then
    echo "按需构建 pyadamas_rt_debug（$BUILD_DIR）" >&2
    cmake --build "$BUILD_DIR" --target pyadamas_rt_debug -j"${PYADAMAS_BUILD_JOBS:-$(nproc 2>/dev/null || echo 4)}" >&2 || exit 2
fi

# cimport's link "tests/memdebug/oob.c" resolves relative to the repo root (same as
# tests/run/*.cpya), so always run from the repo root.
cd "$ROOT" || exit 2

echo "=== 1) 默认（两个开关都关）：越界写是盲区 ==="
if ! "$PY" build --rebuild -o "$WORK/demo" "$DEMO" >/dev/null 2>"$WORK/build.err"; then
    echo "BUILD FAILED"; cat "$WORK/build.err"; exit 2
fi
"$WORK/demo" >/dev/null 2>&1
echo "exit=$?（越界写没有被打断；具体是否崩坏取决于堆布局）"

echo
echo "=== 2) PYADAMAS_CANARY=1：释放时校验尾部 canary ==="
if ! PYADAMAS_CANARY=1 "$PY" build --rebuild -o "$WORK/demo_can" "$DEMO" \
        >/dev/null 2>"$WORK/build2.err"; then
    echo "BUILD FAILED"; cat "$WORK/build2.err"; exit 2
fi
out=$(PYADAMAS_CANARY=1 "$WORK/demo_can" 2>&1)
rc=$?
printf '%s\n' "$out"
echo "exit=$rc"
case "$out" in
    *"canary 被踩"*) echo "CANARY OK：抓到越界写";;
    *) echo "CANARY FAIL：期望 stderr 出现「canary 被踩」"; exit 1;;
esac

echo
echo "=== 3) PYADAMAS_GUARD=1：对象尾部紧跟 PROT_NONE 页 ==="
if ! PYADAMAS_GUARD=1 "$PY" build --rebuild -o "$WORK/demo_grd" "$DEMO" \
        >/dev/null 2>"$WORK/build3.err"; then
    echo "BUILD FAILED"; cat "$WORK/build3.err"; exit 2
fi
PYADAMAS_GUARD=1 "$WORK/demo_grd" >/dev/null 2>&1
rc=$?
echo "exit=$rc（139 = SIGSEGV，越界写当场触发）"
if [ "$rc" -eq 139 ]; then
    echo "GUARD OK：抓到越界写"
else
    echo "GUARD FAIL：期望 exit=139"; exit 1
fi
