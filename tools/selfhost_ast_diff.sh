#!/usr/bin/env bash
# tools/selfhost_ast_diff.sh —— 自举解析器对拍：selfhost/parser.py（pa）vs stage0 `pyadamas ast`
#
# 口径：语料 = tests/run/*.py 中 stage0 `ast` 能成功的文件（即 stage0 check 可通过），
#       逐个比较两边的 stdout 是否逐字节相同。
# 说明：stage0 的 `ast` 在 dump 前会跑 desugar（lambda/genexp/map/filter/slice 改写）
#       与 typecheck（dataclass 展开、big 字面量改写），pa 解析器只做「词法+语法」。
#       为此失败分两类报告：
#         transform-gap = gold 里出现脱糖/类型检查生成物（__pyadamas$ / __pa_dc 等），属解析器范围外；
#         parser-mismatch = 其余（真正的解析器差异）。
#
# 用法: tools/selfhost_ast_diff.sh [--limit N] [--stage0 PATH] [--work DIR] [--refresh]
#   --limit N    只跑前 N 个语料（快速冒烟）
#   --stage0 P   指定 stage0 编译器（默认 build/lead/pyadamas）
#   --work D     工作目录（默认 $TMPDIR/selfhost_ast_diff；golden 缓存放在这里）
#   --refresh    强制重生成 golden（默认按源文件 mtime 增量）
#
# 退出码：0 = 无 parser-mismatch 且无解析错误；1 = 有真正的解析器差异；2 = 环境/构建问题。
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
STAGE0=${PYADAMAS_STAGE0:-$ROOT/build/lead/pyadamas}
LIMIT=0
WORK=${TMPDIR:-/tmp}/selfhost_ast_diff
REFRESH=0

while [ $# -gt 0 ]; do
  case "$1" in
    --limit) LIMIT=$2; shift 2 ;;
    --stage0) STAGE0=$2; shift 2 ;;
    --work) WORK=$2; shift 2 ;;
    --refresh) REFRESH=1; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

if [ ! -x "$STAGE0" ]; then
  echo "stage0 compiler not found/executable: $STAGE0" >&2
  echo "hint: pass --stage0 PATH or set PYADAMAS_STAGE0" >&2
  exit 2
fi

PARSER=$ROOT/selfhost/parser.py
if [ ! -f "$PARSER" ]; then
  echo "parser source not found: $PARSER" >&2
  exit 2
fi

mkdir -p "$WORK/gold" || exit 2
BIN=$WORK/parser.pa

# ---- 1. 用 stage0 编译 pa 解析器（私有目录，不碰 build/lead 的产物） ----
t_start=$(date +%s%N)
if ! "$STAGE0" build -o "$BIN" "$PARSER" >"$WORK/build.log" 2>&1; then
  echo "FAIL: stage0 cannot build selfhost/parser.py" >&2
  tail -20 "$WORK/build.log" >&2
  exit 2
fi
t_built=$(date +%s%N)
build_ms=$(( (t_built - t_start) / 1000000 ))

# ---- 2. 语料：tests/run/*.py 中 stage0 ast 成功的文件 ----
corpus=0; ast_ok=0; ast_skip=0
pass=0; bad_parse=0; mismatch=0; tgap=0
run_ns=0; ast_ns=0
: > "$WORK/fails.txt"

for f in "$ROOT"/tests/run/*.py; do
  [ -f "$f" ] || continue
  corpus=$((corpus+1))
  if [ "$LIMIT" -gt 0 ] && [ "$corpus" -gt "$LIMIT" ]; then break; fi
  b=$(basename "$f" .py)
  gold=$WORK/gold/$b.ast
  # golden 增量缓存：源文件比 golden 新才重跑 stage0
  if [ "$REFRESH" = 1 ] || [ ! -f "$gold" ] || [ "$f" -nt "$gold" ]; then
    rm -f "$gold"
    t0=$(date +%s%N)
    if ! "$STAGE0" ast "$f" >"$gold.tmp" 2>"$WORK/gold/$b.err"; then
      rm -f "$gold.tmp"
      ast_skip=$((ast_skip+1))
      continue
    fi
    t1=$(date +%s%N)
    ast_ns=$((ast_ns + (t1 - t0)))
    mv "$gold.tmp" "$gold"
  fi
  ast_ok=$((ast_ok+1))

  out=$WORK/out.ast
  t0=$(date +%s%N)
  if ! "$BIN" "$f" >"$out" 2>"$WORK/out.err"; then
    t1=$(date +%s%N)
    run_ns=$((run_ns + (t1 - t0)))
    bad_parse=$((bad_parse+1))
    sig=$(head -1 "$WORK/out.err")
    echo "PARSE_ERR $b :: $sig" >> "$WORK/fails.txt"
    continue
  fi
  t1=$(date +%s%N)
  run_ns=$((run_ns + (t1 - t0)))

  if cmp -s "$out" "$gold"; then
    pass=$((pass+1))
    continue
  fi
  # 分类：gold 含脱糖/类型检查生成物 → transform-gap
  #   - __pyadamas$ / __pa_dc：desugar 合成函数、dataclass 展开
  #   - Constant(big ：typecheck 把 int 字面量改写成 big 字面量/折叠负号
  #   - 源码里出现 lambda / @decorator / slice(：desugar 与 typecheck 会改写 AST
  #     （lambda→合成 def、装饰器→Assign、slice()→SliceExpr）
  if grep -qE -e '__pyadamas[$]' -e '__pa_dc' -e 'Constant[(]big ' "$gold" \
     || grep -qE '^[[:space:]]*@' "$f" || grep -qF 'lambda' "$f" \
     || { grep -qF 'slice(' "$f" && grep -qF 'Slice' "$gold"; }; then
    tgap=$((tgap+1))
    echo "TRANSFORM_GAP $b" >> "$WORK/fails.txt"
  else
    mismatch=$((mismatch+1))
    sig=$(diff "$out" "$gold" | head -1)
    echo "MISMATCH $b :: $sig" >> "$WORK/fails.txt"
  fi
done

t_end=$(date +%s%N)

# ---- 3. 报告 ----
checked=$ast_ok
if [ "$checked" -gt 0 ]; then
  rate=$(awk "BEGIN{printf \"%.1f\", $pass*100.0/$checked}")
else
  rate=0.0
fi
run_ms=$(( run_ns / 1000000 ))
ast_ms=$(( ast_ns / 1000000 ))
total_ms=$(( (t_end - t_start) / 1000000 ))

echo "== selfhost_ast_diff: pa parser vs stage0 ast =="
echo "stage0      : $STAGE0"
echo "parser      : $PARSER ($(wc -l < "$PARSER") lines)"
echo "corpus      : $corpus files scanned, stage0 ast ok=$ast_ok skip=$ast_skip"
echo "pass        : $pass / $checked  (rate ${rate}%)"
echo "mismatch    : $mismatch  (parser-scope diffs)"
echo "transform-gap: $tgap  (desugar/typecheck rewrites, out of parser scope)"
echo "parse-error : $bad_parse"
echo "timing      : build ${build_ms}ms | pa parser run ${run_ms}ms total | stage0 ast ${ast_ms}ms total | wall ${total_ms}ms"
if [ "$checked" -gt 0 ]; then
  echo "timing/file : pa parser $(awk "BEGIN{printf \"%.2f\", $run_ms/$checked}")ms, stage0 ast $(awk "BEGIN{printf \"%.2f\", $ast_ms/$ast_ok}")ms"
fi

if [ -s "$WORK/fails.txt" ]; then
  echo ""
  echo "-- failure classes (top 15):"
  cut -d' ' -f1 "$WORK/fails.txt" | sort | uniq -c | sort -rn | head -15
  echo ""
  echo "-- parser-scope failures (first 15):"
  grep -E '^(MISMATCH|PARSE_ERR)' "$WORK/fails.txt" | head -15
  echo "(full list: $WORK/fails.txt)"
fi

if [ "$mismatch" -gt 0 ] || [ "$bad_parse" -gt 0 ]; then exit 1; fi
exit 0
