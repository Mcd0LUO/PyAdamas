#!/bin/bash
# Test audit: find near-duplicate cases and measure scale, as evidence for what to delete/merge.
# Usage: bash tools/test_audit.sh [--hash]     --hash also prints normalized content hash distribution
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

echo "== 规模 =="
printf 'run=%s fail=%s strict=%s modules=%s\n' \
    "$(ls tests/run/*.py 2>/dev/null | wc -l)" \
    "$(ls tests/fail/*.py 2>/dev/null | wc -l)" \
    "$(ls tests/strict/*.py 2>/dev/null | wc -l)" \
    "$(ls -d tests/modules/*/ 2>/dev/null | wc -l)"
echo
echo "== 同名/近名用例（不同目录下同名 = 冗余候选）=="
for d in run fail strict; do
    [ -d "tests/$d" ] || continue
    ls tests/$d/*.py 2>/dev/null | sed 's#.*/##' | sed 's/\.py$//' | sort
done | sort | uniq -d | sed 's/^/  重复名: /' | head -40
echo
echo "== 未被 quick.list 覆盖的 run 用例数 =="
if [ -f tests/gate/quick.list ]; then
    n=0; tot=0
    for f in tests/run/*.py; do
        tot=$((tot+1)); b=$(basename "$f"); hit=1
        while IFS= read -r pat; do
            case "$pat" in ''|'#'*) continue ;; esac
            case "$b" in $pat) hit=0; break ;; esac
        done < tests/gate/quick.list
        [ $hit -eq 1 ] && n=$((n+1))
    done
    printf '  只在 --full 跑: %s / %s\n' "$n" "$tot"
fi
echo
if [ "${1:-}" = "--hash" ]; then
    echo "== 归一化内容哈希（找逐字/近似重复）=="
    tmp=$(mktemp)
    for d in run; do
        for f in tests/$d/*.py; do
            # Normalize by stripping comments/blank lines/expect block, then hash
            norm=$(sed -n '/^# --- expect ---$/q;p' "$f" | sed -E 's/#.*$//' | sed 's/[[:space:]]+//g' | grep -v '^$' | sort)
            printf '%s\t%s\n' "$(printf '%s' "$norm" | sha256sum | cut -d' ' -f1)" "$f" >> "$tmp"
        done
    done
    cut -f1 "$tmp" | sort | uniq -d | while read -r h; do
        echo "  同内容组:"
        awk -v h="$h" -F'\t' '$1==h {print "    "$2}' "$tmp" | head -6
    done | head -60
    rm -f "$tmp"
fi
