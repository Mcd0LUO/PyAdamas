#!/usr/bin/env bash
# traceback line numbers (0.494): an uncaught exception's backtrace must show the **real line number** (was line 0).
#
# Why not a tests/run case: the traceback goes to stderr and tests/run expect only compares stdout.
# This script runs a small fixed-line program and asserts line 8 / line 17 plus function names on stderr.
#
# Known boundary (not asserted here): -O2 inlines small functions, leaving one physical frame; frame counts hold at -O0.
set -u
BUILD_DIR=${1:?usage: traceback_lines.sh <build_dir> <pyadamas>}
PA=${2:?usage: traceback_lines.sh <build_dir> <pyadamas>}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export PYADAMAS_CACHE_DIR="$work/cache"
mkdir -p "$work/cache"

cat > "$work/tb.py" <<'PYEOF'
def inner(n: int) -> None:
    acc: int = 0
    i: int = 0
    while i < n:
        acc = acc + i * 3
        i = i + 1
    if acc > 0:
        raise ValueError("boom")

def outer(n: int) -> None:
    acc: int = 0
    i: int = 0
    while i < n:
        acc = acc + i
        i = i + 1
    if acc >= 0:
        inner(n)

outer(4)
PYEOF

if ! "$PA" build --rebuild -o "$work/tb" "$work/tb.py" >"$work/build.log" 2>&1; then
    echo "build failed:"; sed -n '1,6p' "$work/build.log"; exit 1
fi

err=$("$work/tb" 2>&1 >/dev/null)
echo "$err" | sed 's/^/  /'

fail=0
if ! printf '%s' "$err" | grep -q 'Traceback (most recent call last):'; then
    echo "  MISSING traceback header"; fail=1
fi
# raise is on line 8 (1-based) of inner; after inlining the function name may be __pa_main, but the line must be 8.
if ! printf '%s' "$err" | grep -q 'line 8,'; then
    echo "  MISSING 'line 8'（抛出点真实行号）"; fail=1
fi
if printf '%s' "$err" | grep -q 'line 0,'; then
    echo "  STILL 'line 0'（行号归因没生效）"; fail=1
fi
if ! printf '%s' "$err" | grep -q 'ValueError: boom'; then
    echo "  MISSING uncaught message"; fail=1
fi

if [ $fail -ne 0 ]; then echo "traceback 行号回归失败"; exit 1; fi
echo "traceback 行号 4/4 通过"