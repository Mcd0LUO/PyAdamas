#!/usr/bin/env bash
# check_binary_size.sh -- artifact size regression (added 0.951)
#
# Why this gate: since 2026-11-30, hello artifacts grew from 88 KB to 1.51 MB
# (g_heaps in runtime/rt_core.c fell into .data because its first element had a non-zero
#  initializer, so every executable carried 1.34 MB of static zeros), with no gate noticing for 10 days.
# Size is the most basic usability property of an executable and needs a hard assertion.
#
# The check is on the .data section size, not the total file size:
#   - total size is noisy (runtime implementation, debug info, compile options);
#   - .data is initialized data -- large .data usually means a big array was misplaced into
#     .data instead of .bss (zero-initialized data takes no file bytes). That was the regression shape.
#
# Usage: bash tests/check_binary_size.sh [pyadamas binary path]
# Exit code: 0 pass; 1 over the limit.
set -u

cd "$(dirname "$0")/.." || exit 2

PA="${1:-build/lead/pyadamas}"
if [ ! -x "$PA" ]; then
    echo "check_binary_size: 找不到编译器 $PA（先构建）" >&2
    exit 2
fi

# Threshold: 2x headroom. Currently hello artifact is ~205 KB with .data ~56 B.
# Once .data exceeds 256 KB, some big array was stuffed into the initialized segment again.
DATA_LIMIT=$((256 * 1024))
TOTAL_LIMIT=$((1024 * 1024))

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

printf 'print("hello")\n' > "$tmp/hello.py"
if ! "$PA" build --rebuild -O2 -o "$tmp/hello" "$tmp/hello.py" >/dev/null 2>&1; then
    echo "check_binary_size: 编译 hello 失败" >&2
    exit 2
fi

total=$(stat -c %s "$tmp/hello")
data=$(size -A "$tmp/hello" 2>/dev/null | awk '$1 == ".data" {print $2}')
data=${data:-0}

printf '  hello 产物: %s 字节（.data %s 字节）\n' "$total" "$data"

rc=0
if [ "$data" -gt "$DATA_LIMIT" ]; then
    printf '  FAIL: .data 段 %s > %s —— 疑似大数组落进已初始化数据段（应放 .bss）\n' \
        "$data" "$DATA_LIMIT"
    printf '        排查：nm -S --size-sort <产物> | tail -5 看哪个符号最大\n'
    rc=1
fi
if [ "$total" -gt "$TOTAL_LIMIT" ]; then
    printf '  FAIL: 产物 %s 字节 > %s\n' "$total" "$TOTAL_LIMIT"
    rc=1
fi

if [ "$rc" -eq 0 ]; then
    echo "  OK"
fi
exit "$rc"
