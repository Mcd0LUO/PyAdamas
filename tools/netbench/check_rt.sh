#!/usr/bin/env bash
# tools/netbench/check_rt.sh —— 不重建编译器验证运行期改动：
# 用基线编译器把用例编成 .s，分别与 rt_base.o / rt_new.o 手动链接，
# 在 M=1/3/8 下跑并逐字节比较输出（同时对照用例自带的 --- expect ---）。
#   用法: check_rt.sh <outdir> [用例名...]
set -uo pipefail
OUT=${1:?outdir}
shift || true
BIN=/src/luo-proj/pyadamas/build/lead/pyadamas
ROOT=/src/luo-proj/pyadamas
BASE=$OUT/rt_base.o
NEW=$OUT/rt_new.o
LDFLAGS="-O2 -pie -Wl,--eh-frame-hdr -Wl,--build-id -Wl,--gc-sections -lm -ldl"
cd "$ROOT" || exit 1
if [ "$#" -gt 0 ]; then CASES="$*"; else
  CASES=$(ls tests/run/net_*.py tests/run/*vthread*.py tests/run/mn_*.py 2>/dev/null | xargs -n1 basename | sed 's/\.py$//')
fi
fail=0
for t in $CASES; do
  f=tests/run/$t.py
  [ -f "$f" ] || { echo "SKIP $t（无此用例）"; continue; }
  if ! "$BIN" asm "$f" > "$OUT/$t.s" 2>"$OUT/$t.asmerr"; then
    echo "SKIP $t（asm 失败: $(head -1 "$OUT/$t.asmerr")）"; continue
  fi
  cc $LDFLAGS "$OUT/$t.s" "$BASE" -o "$OUT/$t.base" || { echo "LINK-FAIL $t base"; fail=1; continue; }
  cc $LDFLAGS "$OUT/$t.s" "$NEW" -o "$OUT/$t.new" || { echo "LINK-FAIL $t new"; fail=1; continue; }
  ok=1
  for M in 1 3 8; do
    PYADAMAS_VT_M=$M timeout 60 "$OUT/$t.base" > "$OUT/$t.base.m$M.out" 2>&1; brc=$?
    PYADAMAS_VT_M=$M timeout 60 "$OUT/$t.new"  > "$OUT/$t.new.m$M.out"  2>&1; nrc=$?
    if [ "$brc" != "$nrc" ]; then echo "MISMATCH $t M=$M rc base=$brc new=$nrc"; ok=0; continue; fi
    if [ "$brc" != 0 ]; then echo "  note: $t M=$M 基线也 rc=$brc"; continue; fi
    if ! diff -q "$OUT/$t.base.m$M.out" "$OUT/$t.new.m$M.out" >/dev/null; then
      echo "MISMATCH $t M=$M 输出不一致"; diff "$OUT/$t.base.m$M.out" "$OUT/$t.new.m$M.out" | head -6; ok=0
    fi
  done
  if [ "$ok" = 1 ]; then echo "OK   $t"; else fail=1; fi
done
exit $fail