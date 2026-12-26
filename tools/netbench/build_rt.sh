#!/usr/bin/env bash
# tools/netbench/build_rt.sh -- relink runtime objects with ld -r from
# "baseline compiler runtime objects + changed TUs in this worktree" for A/B linking
# (does not build the compiler).
#   Usage: build_rt.sh <worktree> <outdir>
#   Output: <outdir>/rt_base.o (unchanged baseline), <outdir>/rt_new.o (changed in this worktree)
set -euo pipefail
WT=${1:?worktree}
OUT=${2:?outdir}
RT=${PYADAMAS_LEAD_BUILD:-/src/luo-proj/pyadamas/build/lead}
PARTS="core exc eh gen async task fd agen str list dict slice class math complex buffer format file random os subprocess time stdlib json re functools datetime deque hash debug personality diag cffi vthread any lang big del templ net dyn"
CFLAGS="-O2 -Wall -Wextra -Werror -ffunction-sections -fdata-sections -I $WT/runtime"
mkdir -p "$OUT"
objs=""
for p in $PARTS; do objs="$objs $RT/rt_$p.o"; done
ld -r -o "$OUT/rt_base.o" $objs
# new: recompile only changed TUs (GIL removal touched core/math/net/vthread; others still use baseline objects)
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
