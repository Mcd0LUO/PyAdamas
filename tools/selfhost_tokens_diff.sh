#!/usr/bin/env bash
# selfhost_tokens_diff.sh -- 对拍 pa 版词法器与 stage0 的 `pyadamas tokens`。
#
# 做法：用 stage0 编译 selfhost/lexer.py 得到 pa 词法器，再对 tests/run 每个 .py
# 分别跑两边，逐字节比较 stdout（同时要求退出码一致）。
#
# 用法：
#   tools/selfhost_tokens_diff.sh [--limit N] [--all] [-v] [--corpus DIR]
#     --limit N   只跑按名字排序的前 N 个文件（默认 50；--all 等价 --limit 0）
#     -v          失败时打印 diff 头几行
# 环境：
#   PYADAMAS=<stage0 编译器>  默认 <repo>/build/lead/pyadamas
# 退出码：0 = 全部逐字节一致；1 = 有差异/构建失败。
set -uo pipefail

LIMIT=50
VERBOSE=0
CORPUS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --limit)
      LIMIT="${2:-}"
      case "$LIMIT" in ''|*[!0-9]*) echo "--limit needs a number" >&2; exit 2 ;; esac
      shift 2 ;;
    --all) LIMIT=0; shift ;;
    -v|--verbose) VERBOSE=1; shift ;;
    --corpus) CORPUS="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

ROOT=$(cd "$(dirname "$0")/.." && pwd)
if [ -n "${PYADAMAS:-}" ]; then
  COMPILER=$PYADAMAS
elif [ -x "$ROOT/build/lead/pyadamas" ]; then
  COMPILER=$ROOT/build/lead/pyadamas
elif [ -x "$ROOT/build/dev/pyadamas" ]; then
  COMPILER=$ROOT/build/dev/pyadamas
else
  COMPILER=$ROOT/build/lead/pyadamas
fi
SRC=$ROOT/src/frontend/lexer.py
if [ -z "$CORPUS" ]; then CORPUS=$ROOT/tests/run; fi
if [ ! -x "$COMPILER" ]; then
  echo "stage0 compiler not found/executable: $COMPILER" >&2
  echo "set PYADAMAS=/path/to/pyadamas" >&2
  exit 1
fi
if [ ! -f "$SRC" ]; then echo "missing $SRC" >&2; exit 1; fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

now_ms() { local ns; ns=$(date +%s%N); echo $((10#$ns / 1000000)); }
t0=$(now_ms)
"$COMPILER" build -o "$WORK/pa_lexer" "$SRC" >"$WORK/build.log" 2>&1
build_rc=$?
t1=$(now_ms)
if [ $build_rc -ne 0 ]; then
  echo "BUILD FAILED (rc=$build_rc): $SRC"
  sed -n '1,40p' "$WORK/build.log"
  exit 1
fi
echo "compiled: $SRC -> pa_lexer in $((t1 - t0)) ms"

mapfile -t FILES < <(ls "$CORPUS"/*.py 2>/dev/null | sort)
total_all=${#FILES[@]}
if [ "$total_all" -eq 0 ]; then echo "no .py files in $CORPUS" >&2; exit 1; fi
if [ "$LIMIT" -gt 0 ] && [ "$LIMIT" -lt "$total_all" ]; then
  FILES=("${FILES[@]:0:$LIMIT}")
fi
total=${#FILES[@]}

pass=0
fail=0
stage0_nonzero=0
pa_ms_total=0
pa_ms=0
declare -a FAILS=()
for f in "${FILES[@]}"; do
  base=$(basename "$f")
  "$COMPILER" tokens "$f" >"$WORK/a.out" 2>"$WORK/a.err"
  rc_a=$?
  if [ $rc_a -ne 0 ]; then stage0_nonzero=$((stage0_nonzero + 1)); fi
  s=$(now_ms)
  "$WORK/pa_lexer" "$f" >"$WORK/b.out" 2>"$WORK/b.err"
  rc_b=$?
  e=$(now_ms)
  pa_ms=$((e - s))
  pa_ms_total=$((pa_ms_total + pa_ms))
  if [ $rc_a -eq 0 ] && [ $rc_b -eq 0 ] && cmp -s "$WORK/a.out" "$WORK/b.out"; then
    pass=$((pass + 1))
    continue
  fi
  if [ $rc_a -ne 0 ] && [ $rc_b -ne 0 ] && cmp -s "$WORK/a.out" "$WORK/b.out"; then
    pass=$((pass + 1))
    continue
  fi
  fail=$((fail + 1));
  reason="stdout-diff"
  if ! cmp -s "$WORK/a.out" "$WORK/b.out"; then reason="stdout-diff"; fi
  if [ $rc_a -ne $rc_b ]; then reason="exit-$rc_a-vs-$rc_b"; fi
  FAILS+=("$base ($reason)")
  if [ "$VERBOSE" -eq 1 ]; then
    echo "--- FAIL $base ($reason)"
    diff -u "$WORK/a.out" "$WORK/b.out" | head -12
    head -2 "$WORK/b.err" | sed 's/^/  pa.err: /'
  fi
done

if [ "$total" -gt 0 ]; then pct=$((pass * 1000 / total)); else pct=0; fi
echo "pass: $pass/$total ($((pct / 10)).$((pct % 10))%)"
echo "stage0-nonzero: $stage0_nonzero"
if [ "$total" -gt 0 ]; then
  avg=$((pa_ms_total / total))
else avg=0; fi
echo "pa-lexer time: ${pa_ms_total} ms total, ${avg} ms/file avg (wall, includes process start)"
if [ "$fail" -gt 0 ]; then
  echo "failures ($fail):"
  printf '  %s\n' "${FAILS[@]:0:25}"
  if [ "$fail" -gt 25 ]; then echo "  ... ($((fail - 25)) more)"; fi
  exit 1
fi
echo "ALL BYTE-IDENTICAL"
exit 0
