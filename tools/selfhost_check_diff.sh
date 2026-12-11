#!/usr/bin/env bash
# tools/selfhost_check_diff.sh —— 自举类型检查对拍：selfhost/typecheck.py（pa）vs stage0 `pyadamas check`
#
# 口径：
#   语料 = tests/run/*.py + tests/fail/*.py + tests/strict/*.py（tests/run 为 stage0 check 正例，
#          tests/fail / tests/strict 为反例；反例中 check 通过的（如 contract_*）也按 golden 计）。
#   对每个文件比较两边的**退出码类别**（0 vs 非 0）；两边都非 0 时再比较**首条错误行号**
#   （取 stderr 中第一条含 ": error:" 的行；stage0 的 note: 行跳过）。
#   自举 typecheck 只实现子集：无法建模的语义保守放行（不报错），因此负例漏报会单独统计。
#
# 用法: tools/selfhost_check_diff.sh [--limit N] [--stage0 PATH] [--work DIR] [--refresh]
#                               [--threshold P]
#   --limit N    只跑前 N 个语料（快速冒烟）
#   --stage0 P   指定 stage0 编译器（默认 build/lead/pyadamas）
#   --work D     工作目录（默认 $TMPDIR/selfhost_check_diff；golden 缓存放在这里）
#   --refresh    强制重生成 golden（默认按源文件 mtime 增量）
#   --threshold P  整体一致率门槛（默认 85.0），未达标退出 1
#
# 退出码：0 = 一致率达标；1 = 未达标；2 = 环境/构建问题。
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
STAGE0=${PYADAMAS_STAGE0:-$ROOT/build/lead/pyadamas}
LIMIT=0
WORK=${TMPDIR:-/tmp}/selfhost_check_diff
REFRESH=0
THRESHOLD=85.0

while [ $# -gt 0 ]; do
  case "$1" in
    --limit) LIMIT=$2; shift 2 ;;
    --stage0) STAGE0=$2; shift 2 ;;
    --work) WORK=$2; shift 2 ;;
    --refresh) REFRESH=1; shift ;;
    --threshold) THRESHOLD=$2; shift 2 ;;
    -h|--help) sed -n "2,26p" "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

if [ ! -x "$STAGE0" ]; then
  echo "stage0 compiler not found/executable: $STAGE0" >&2
  echo "hint: pass --stage0 PATH or set PYADAMAS_STAGE0" >&2
  exit 2
fi

# R43：typecheck.py 已拆成 5 段（不是独立模块）。module-build（from parser import）
# 用的整模块文件由 tools/selfhost_manifest.py 生成到 $WORK/modules（parser.py 同目录）。
MODSRC=$WORK/modules
mkdir -p "$MODSRC" "$WORK/gold" || exit 2
if ! python3 "$ROOT/tools/selfhost_manifest.py" --emit-modules "$MODSRC"; then
  echo "FAIL: cannot emit selfhost modules" >&2
  exit 2
fi
TC=$MODSRC/typecheck.py
if [ ! -f "$TC" ]; then
  echo "typecheck source not found: $TC" >&2
  exit 2
fi
BIN=$WORK/typecheck.pa

# ---- 1. 用 stage0 编译 pa typecheck（私有目录，不碰 build/lead 的产物） ----
t_start=$(date +%s%N)
if ! ( cd "$MODSRC" && "$STAGE0" build -O2 typecheck.py -o "$BIN" ) >"$WORK/build.log" 2>&1; then
  echo "FAIL: stage0 cannot build $TC" >&2
  tail -20 "$WORK/build.log" >&2
  exit 2
fi
t_built=$(date +%s%N)
build_ms=$(( (t_built - t_start) / 1000000 ))

first_err_line() {
  # $1 = stderr 文件；输出首条 ": error:" 行的行号（没有则空）
  awk -F: '/error:/ { print $2; exit }' "$1"
}

# ---- 2. 逐个语料对拍 ----
corpus=0; checked=0; agree=0; pos_ok=0; pos_tot=0; neg_ok=0; neg_tot=0
fp=0; fn=0; line_ok=0; line_tot=0; parse_err=0; our_crash=0
: > "$WORK/fails.txt"
: > "$WORK/linefails.txt"
: > "$WORK/fp.txt"
: > "$WORK/fn.txt"

run_case() {
  f=$1
  [ -f "$f" ] || return 0
  corpus=$((corpus+1))
  if [ "$LIMIT" -gt 0 ] && [ "$corpus" -gt "$LIMIT" ]; then return 1; fi
  rel=${f#"$ROOT"/}
  dir=$(dirname "$rel")
  base=$(basename "$f" .py)
  gold=$WORK/gold/${dir//\//_}_$base.txt
  if [ "$REFRESH" = 1 ] || [ ! -f "$gold" ] || [ "$f" -nt "$gold" ]; then
    rm -f "$gold"
    if "$STAGE0" check "$f" >/dev/null 2>"$WORK/gold.err"; then grc=0; else grc=$?; fi
    gl=$(first_err_line "$WORK/gold.err")
    printf "%s|%s\n" "$grc" "$gl" > "$gold.tmp" && mv "$gold.tmp" "$gold"
  fi
  grc=$(cut -d"|" -f1 "$gold")
  gl=$(cut -d"|" -f2 "$gold")
  checked=$((checked+1))
  if "$BIN" "$f" >/dev/null 2>"$WORK/our.err"; then orc=0; else orc=$?; fi
  ol=$(first_err_line "$WORK/our.err")
  if [ "$orc" = 0 ] && [ "$grc" = 0 ]; then pos_tot=$((pos_tot+1)); fi
  if [ "$grc" != 0 ]; then neg_tot=$((neg_tot+1)); fi
  if [ "$grc" = 0 ] && [ "$orc" = 0 ]; then
    agree=$((agree+1)); pos_ok=$((pos_ok+1))
  elif [ "$grc" != 0 ] && [ "$orc" != 0 ]; then
    agree=$((agree+1)); neg_ok=$((neg_ok+1))
    line_tot=$((line_tot+1))
    if [ -n "$gl" ] && [ -n "$ol" ] && [ "$gl" = "$ol" ]; then
      line_ok=$((line_ok+1))
    else
      echo "$rel gold_line=$gl our_line=$ol gold_msg=$(head -1 "$WORK/gold.err")" >> "$WORK/linefails.txt"
    fi
  elif [ "$grc" = 0 ] && [ "$orc" != 0 ]; then
    fp=$((fp+1))
    echo "$rel :: our=$(head -1 "$WORK/our.err")" >> "$WORK/fp.txt"
  else
    fn=$((fn+1))
    echo "$rel :: gold=$(head -1 "$WORK/gold.err")" >> "$WORK/fn.txt"
  fi
  echo "CASE $rel grc=$grc orc=$orc gl=$gl ol=$ol" >> "$WORK/fails.txt"
  return 0
}

for d in tests/run tests/fail tests/strict; do
  for f in "$ROOT/$d"/*.py; do
    run_case "$f" || break
  done
  if [ "$LIMIT" -gt 0 ] && [ "$corpus" -ge "$LIMIT" ]; then break; fi
done

t_end=$(date +%s%N)

# ---- 3. 报告 ----
if [ "$checked" -gt 0 ]; then
  rate=$(awk "BEGIN{printf \"%.1f\", $agree*100.0/$checked}")
else
  rate=0.0
fi
if [ "$neg_tot" -gt 0 ]; then
  neg_rate=$(awk "BEGIN{printf \"%.1f\", $neg_ok*100.0/$neg_tot}")
else
  neg_rate=0.0
fi
if [ "$line_tot" -gt 0 ]; then
  line_rate=$(awk "BEGIN{printf \"%.1f\", $line_ok*100.0/$line_tot}")
else
  line_rate=0.0
fi
total_ms=$(( (t_end - t_start) / 1000000 ))

echo "== selfhost_check_diff: pa typecheck vs stage0 check =="
echo "stage0      : $STAGE0"
echo "typecheck   : $TC ($(wc -l < "$TC") lines)"
echo "corpus      : $corpus files scanned, checked=$checked"
echo "agreement   : $agree / $checked  (rate ${rate}%, threshold ${THRESHOLD}%)"
echo "  positive  : $pos_ok / $pos_tot  (stage0-check-pass files also pass here)"
echo "  negative  : $neg_ok / $neg_tot  (stage0-check-fail files also fail here)"
echo "first-line  : $line_ok / $line_tot  (${line_rate}% of both-fail cases)"
echo "false-pos   : $fp   (our error, stage0 ok)"
echo "false-neg   : $fn   (our ok, stage0 error)"
echo "timing      : build ${build_ms}ms | wall ${total_ms}ms"

if [ -s "$WORK/fp.txt" ]; then
  echo ""
  echo "-- false positives (first 20):"
  head -20 "$WORK/fp.txt"
  echo "(full list: $WORK/fp.txt)"
fi
if [ -s "$WORK/fn.txt" ]; then
  echo ""
  echo "-- false negatives (first 20):"
  head -20 "$WORK/fn.txt"
  echo "(full list: $WORK/fn.txt)"
fi

ok=$(awk "BEGIN{print ($rate >= $THRESHOLD) ? 0 : 1}")
exit "$ok"
