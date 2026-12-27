#!/usr/bin/env bash
# Whole-program artifact cache regression (0.478, first P4 incremental-rebuild cut)
#
# The invariant is that the key covers every link input: any change must miss,
# identical input must hit and the artifact must run. Usage:
#   bash tests/progcache.sh [pyadamas path]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PA=${1:-$ROOT/build/dev/pyadamas}
if [ ! -x "$PA" ]; then echo "progcache: 找不到可执行文件 $PA" >&2; exit 2; fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
export PYADAMAS_CACHE_DIR="$WORK/cache"
export PYADAMAS_PROGCACHE_DEBUG=1

fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s: want %s, got %s\n' "$1" "$2" "$3"; fail=1; }

# Run the compiler once (rest of args) and read the progcache action
pc() { "$PA" "$@" 2>&1 >/dev/null | grep -o 'progcache] \(store\|hit\)' | head -1 | sed 's/progcache] //'; }
expect() { local name=$1 want=$2; shift 2; local got; got=$(pc "$@"); [ "$got" = "$want" ] && ok "$name" || bad "$name" "$want" "$got"; }

printf 'print("hello")\n' > "$WORK/a.py"
printf 'print("hello2")\n' > "$WORK/b.py"

# 1) first store; same output path hit; different output path hit and writes the artifact
expect "首次构建 store" store build -O2 -o "$WORK/p1" "$WORK/a.py"
expect "同输出路径 hit" hit build -O2 -o "$WORK/p1" "$WORK/a.py"
got=$(pc build -O2 -o "$WORK/p2" "$WORK/a.py")
[ "$got" = "hit" ] && ok "换输出路径 hit" || bad "换输出路径 hit" hit "$got"
[ -x "$WORK/p2" ] && ok "缓存产物已写出且可执行" || bad "缓存产物可执行" yes no
got=$("$WORK/p2" 2>&1); [ "$got" = "hello" ] && ok "缓存产物输出正确" || bad "缓存产物输出" hello "$got"
cmp -s "$WORK/p1" "$WORK/p2" && ok "产物与输出路径无关（cmp 相同）" || bad "产物与输出路径无关" same different

# 2) source change / -O level / --asan must miss
expect "源码变更 miss" store build -O2 -o "$WORK/p1" "$WORK/b.py"
expect "-O0 键不同" store build -O0 -o "$WORK/p3" "$WORK/b.py"
expect "-O2 回到旧键 hit" hit build -O2 -o "$WORK/p1" "$WORK/b.py"
expect "--asan 键不同" store build --asan -O2 -o "$WORK/p6" "$WORK/a.py"

# 3) toolchain fingerprint enters the key (same objects, different compiler identity -> must miss)
a=$(PYADAMAS_TOOLCHAIN_ID=A "$PA" build -O2 -o "$WORK/p4" "$WORK/a.py" 2>&1 >/dev/null | grep -o 'store\|hit' | head -1)
b=$(PYADAMAS_TOOLCHAIN_ID=B "$PA" build -O2 -o "$WORK/p5" "$WORK/a.py" 2>&1 >/dev/null | grep -o 'store\|hit' | head -1)
[ "$a" = "store" ] && [ "$b" = "store" ] && ok "toolchain 指纹进键" || bad "toolchain 进键" "store/store" "$a/$b"

# 4) both switches bypass the cache
a=$(pc build --rebuild -O2 -o "$WORK/p1" "$WORK/b.py")
[ -z "$a" ] && ok "--rebuild 绕过缓存" || bad "--rebuild 绕过" "(无输出)" "$a"
a=$(PYADAMAS_NO_PROGCACHE=1 "$PA" build -O2 -o "$WORK/p1" "$WORK/b.py" 2>&1 >/dev/null | grep -c progcache)
[ "$a" = "0" ] && ok "PYADAMAS_NO_PROGCACHE=1 绕过缓存" || bad "NO_PROGCACHE" 0 "$a"

# 5) run hits on the second call and output is correct
"$PA" run "$WORK/a.py" >/dev/null 2>&1
out=$(PYADAMAS_PROGCACHE_DEBUG=1 "$PA" run "$WORK/a.py" 2>&1)
if echo "$out" | grep -q 'progcache] hit' && echo "$out" | grep -q 'hello'; then
    ok "run 命中且输出正确"
else
    bad "run 命中" "hit+hello" "$(echo "$out" | tr '\n' ' ')"
fi

# 6) after clearing the cache: miss first, then hit
rm -rf "$PYADAMAS_CACHE_DIR/progcache"
expect "清缓存后 miss" store build -O2 -o "$WORK/p1" "$WORK/b.py"
expect "重建后 hit" hit build -O2 -o "$WORK/p1" "$WORK/b.py"

if [ "$fail" -eq 0 ]; then echo "progcache ok"; else echo "progcache FAILED"; fi
exit "$fail"
