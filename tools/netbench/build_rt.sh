#!/usr/bin/env bash
# tools/netbench/build_rt.sh —— 用「基线编译器的运行时对象 + 本 worktree 的改动 TU」
# 重新 ld -r 出运行期对象，供 A/B 链接用（不构建编译器）。
#   用法: build_rt.sh <worktree> <outdir>
#   产物: <outdir>/rt_base.o（未改动基线）、<outdir>/rt_new.o（本 worktree 改动）
set -euo pipefail
WT=${1:?worktree}
OUT=${2:?outdir}
RT=${PYADAMAS_LEAD_BUILD:-/src/luo-proj/pyadamas/build/lead}
PARTS="core exc eh gen async task fd agen str list dict slice class math complex buffer format file random os subprocess time stdlib json re functools datetime deque hash debug personality diag cpy cffi vthread any lang big del templ net dyn"
CFLAGS="-O2 -Wall -Wextra -Werror -ffunction-sections -fdata-sections -I $WT/runtime"
mkdir -p "$OUT"
objs=""
for p in $PARTS; do objs="$objs $RT/rt_$p.o"; done
ld -r -o "$OUT/rt_base.o" $objs
# new: 只重编译改动的 TU（R18 删 GIL 动了 core/math/net/vthread；其余仍用基线对象）
CHANGED="core math net vthread"
for p in $CHANGED; do
  cc $CFLAGS -c "$WT/runtime/rt_$p.c" -o "$OUT/rt_${p}_new.o"
done
objs2=""
for p in $PARTS; do
  case " $CHANGED " in
    *" $p "*) objs2="$objs2 $OUT/rt_${p}_new.o" ;;
    *) objs2="$objs2 $RT/rt_$p.o" ;;
  esac
done
ld -r -o "$OUT/rt_new.o" $objs2
echo "rt_base.o / rt_new.o 就绪: $OUT"
