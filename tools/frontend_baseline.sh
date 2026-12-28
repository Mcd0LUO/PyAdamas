#!/usr/bin/env bash
# Collect frontend check baseline counts across syntax, default, lenient, and imports modes.
# Usage: bash tools/frontend_baseline.sh [stdlib_dir] [compiler]
set -u
STDLIB=${1:-/usr/lib/python3.14}
PA=${2:-build/native/pyadamas}
[ -x "$PA" ] || { echo "找不到编译器：$PA" >&2; exit 2; }
[ -d "$STDLIB" ] || { echo "找不到标准库目录：$STDLIB" >&2; exit 2; }

# Historical modes must be understood before collecting any counts.
probe=$(mktemp --suffix=.py) || exit 2
trap 'rm -f "$probe"' EXIT
printf "x = 1\n" > "$probe"
for mode in "" "--syntax" "--no-imports --lenient-names" "--imports"; do
    read -r -a flags <<< "$mode"
    if ! "$PA" check "${flags[@]}" "$probe" >/dev/null; then
        echo "Historical baseline unavailable: check $mode failed its valid-input probe" >&2
        exit 2
    fi
done

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1

FILES=$(find "$STDLIB" -name '*.py' -type f | sort)
TOTAL=$(printf '%s\n' "$FILES" | wc -l)

count() {
    local mode="$*"
    printf '%s\n' "$FILES" | xargs -P8 -I{} sh -c "\"\$0\" check $mode \"\$1\" >/dev/null 2>&1 && echo ok" "$PA" {} | wc -l
}

echo "stdlib: $STDLIB"
echo "binary: $PA（$( "$PA" deps --json /dev/stdin <<< 'x=1' 2>/dev/null | grep -o '"version": "[^"]*"' | head -1)）"
echo "files:  $TOTAL"
echo "syntax:  $(count --syntax)/$TOTAL"
echo "default: $(count)/$TOTAL"
echo "old:     $(count --no-imports --lenient-names)/$TOTAL"
echo "imports: $(count --imports)/$TOTAL"
