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
PARTS=$(sed -n 's/^set(PYADAMAS_RT_PARTS //p' "$WT/CMakeLists.txt" | sed 's/)$//')
[[ -n "$PARTS" ]] || { echo "Missing runtime manifest" >&2; exit 1; }
mkdir -p "$OUT"
# A partition change invalidates per-unit substitution. Compare complete
# runtime objects when the caller supplies a separately built candidate.
if [[ -n "${PYADAMAS_CANDIDATE_BUILD:-}" ]]; then
  cp "$RT/rt.o" "$OUT/rt_base.o"
  cp "$PYADAMAS_CANDIDATE_BUILD/rt.o" "$OUT/rt_new.o"
  exit 0
fi
flags=(-O2 -Wall -Wextra -Werror -ffp-contract=off -ftls-model=local-exec
       -ffunction-sections -fdata-sections -I "$WT/runtime")
base=()
candidate=()
for p in $PARTS; do
  base+=("$RT/rt_$p.o")
  case "$p" in
    core|core_*|math|net|net_*|vthread|vthread_*)
      cc "${flags[@]}" -c "$WT/runtime/rt_$p.c" -o "$OUT/rt_${p}_new.o"
      candidate+=("$OUT/rt_${p}_new.o") ;;
    *) candidate+=("$RT/rt_$p.o") ;;
  esac
done
ld -r -o "$OUT/rt_base.o" "${base[@]}"
ld -r -o "$OUT/rt_new.o" "${candidate[@]}"
echo "rt_base.o / rt_new.o 就绪: $OUT"
