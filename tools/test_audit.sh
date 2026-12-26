#!/bin/bash
# Test audit: find near-duplicate cases and measure suite scale.
# Usage: bash tools/test_audit.sh [--hash]   --hash also prints normalized content hashes
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

echo "== scale =="
printf 'run=%s fail=%s strict=%s modules=%s\n' \
    "$(ls tests/run/*.py 2>/dev/null | wc -l)" \
    "$(ls tests/fail/*.py 2>/dev/null | wc -l)" \
    "$(ls tests/strict/*.py 2>/dev/null | wc -l)" \
    "$(ls -d tests/modules/*/ 2>/dev/null | wc -l)"
echo
echo "== duplicate basenames across run/fail/strict (redundancy candidates) =="
for d in run fail strict; do
    [ -d "tests/$d" ] || continue
    ls tests/$d/*.py 2>/dev/null | sed 's#.*/##' | sed 's/\.py$//' | sort
done | sort | uniq -d | sed 's/^/  duplicate name: /' | head -40
echo
if [ "${1:-}" = "--hash" ]; then
    echo "== normalized content hashes (exact/near duplicates) =="
    tmp=$(mktemp)
    for d in run; do
        for f in tests/$d/*.py; do
            # Normalize by stripping comments/blank lines/expect block, then hash.
            norm=$(sed -n '/^# --- expect ---$/q;p' "$f" | sed -E 's/#.*$//' | sed 's/[[:space:]]+//g' | grep -v '^$' | sort)
            printf '%s\t%s\n' "$(printf '%s' "$norm" | sha256sum | cut -d' ' -f1)" "$f" >> "$tmp"
        done
    done
    cut -f1 "$tmp" | sort | uniq -d | while read -r h; do
        echo "  same-content group:"
        awk -v h="$h" -F'\t' '$1==h {print "    "$2}' "$tmp" | head -6
    done | head -60
    rm -f "$tmp"
fi
