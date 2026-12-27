#!/usr/bin/env bash
# tests/modcache_path.sh -- module cache 'source path enters the key' regression (R32 correctness P0)
#
# Background: module artifact mod.o embeds the absolute source path --
#   * the `__file__` global (lower/lower.cpp stores mod.source_path as its value);
#   * debug info `.Ldbfile: .asciz "<path>"` / `.file 1 "<path>"` / `.loc`.
# So **the source path is a real input of the artifact**: same content, different path must compile separate mod.o files.
# Old key = module name + module version + source content hash [+ toolchain], no path -> same content, different
# path share one cache: build a/p.py then b/p.py and the latter hits the former's artifact, printing
# a/p.py (still reproduces with PYADAMAS_NO_PROGCACHE=1 => the gap is in the module cache layer).
#
# Invariants guarded by this script:
#   1) same cache dir, same content, different paths: each entry's __file__ is its own path;
#      both orders are verified (a then b / b then a);
#   2) module-cache layer alone (PYADAMAS_NO_PROGCACHE=1) still correct -- core assertion;
#   3) imported module (import lib) __file__ follows the project path too;
#   4) the two artifacts differ in bytes (the path really enters the artifact; progcache key derives from .o so they differ too);
#   5) rebuilding the same path still hits (module cache 'cached module' + progcache hit, no performance regression);
#   6) PYADAMAS_INC_PATH=0 falls back to the old key: same content, different path hits the same artifact (old behavior, A/B only).
#
# Usage: bash tests/modcache_path.sh [pyadamas path]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PA=${1:-$ROOT/build/lead/pyadamas}
if [ ! -x "$PA" ]; then echo "modcache_path: 找不到可执行文件 $PA" >&2; exit 2; fi

WORK=$(mktemp -d "${TMPDIR:-/tmp}/modcache_path.XXXXXX") || exit 2
trap 'rm -rf "$WORK"' EXIT
export PYADAMAS_CACHE_DIR="$WORK/cache"

fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s: want %s, got %s\n' "$1" "$2" "$3"; fail=1; }

# -- corpus: entries with the same content in different directories (same p.py name) + projects with imports --
mkdir -p "$WORK/a" "$WORK/b"
cat > "$WORK/a/p.py" <<'EOF'
def main() -> int:
    print(__file__)
    return 0

r: int = main()
EOF
cp "$WORK/a/p.py" "$WORK/b/p.py"

mkdir -p "$WORK/proj1" "$WORK/proj2"
cat > "$WORK/proj1/lib.py" <<'EOF'
def hello(x: int) -> int:
    return x + 1
EOF
cat > "$WORK/proj1/main.py" <<'EOF'
import lib

def main() -> int:
    print(__file__)
    print(lib.__file__)
    print(lib.hello(1))
    return 0

r: int = main()
EOF
cp "$WORK/proj1/lib.py" "$WORK/proj2/lib.py"
cp "$WORK/proj1/main.py" "$WORK/proj2/main.py"

# Compile one entry; on failure print the first 20 log lines and record FAIL. Includes progcache debug output
# so the case can assert that progcache entries for different paths are not reused.
build() { # build <out> <src>
    local out=$1 src=$2
    PYADAMAS_PROGCACHE_DEBUG=1 "$PA" build -O2 -o "$out" "$src" >"$WORK/build.log" 2>&1 && return 0
    sed -n '1,20p' "$WORK/build.log"
    bad "build $(basename "$(dirname "$src")")/$(basename "$src")" 0 1
    return 1
}

out_of() { "$1" 2>&1; }

# 1) default (progcache on): same cache dir, a then b, each points at its own path.
if build "$WORK/out_a" "$WORK/a/p.py" && build "$WORK/out_b" "$WORK/b/p.py"; then
    got=$(out_of "$WORK/out_a")
    [ "$got" = "$WORK/a/p.py" ] && ok "先 a：__file__ = a/p.py" \
        || bad "先 a" "$WORK/a/p.py" "$got"
    got=$(out_of "$WORK/out_b")
    [ "$got" = "$WORK/b/p.py" ] && ok "再 b：__file__ = b/p.py（progcache 开）" \
        || bad "再 b" "$WORK/b/p.py" "$got"
    # b's .o embeds the b path => differs from a's link input => progcache must miss and store,
    # cannot reuse a's whole-program artifact.
    if grep -q 'progcache] hit' "$WORK/build.log"; then
        bad "b 不应命中 a 的 progcache 条目" store hit
    elif grep -q 'progcache] store' "$WORK/build.log"; then
        ok "b 未命中 a 的 progcache 条目（不同 .o ⇒ 新键 store）"
    else
        bad "b 的 progcache 动作" store "(无输出)"
    fi
    cmp -s "$WORK/out_a" "$WORK/out_b" \
        && bad "两个产物字节应不同（路径内嵌）" different same \
        || ok "两个产物字节不同（路径进了产物）"
fi

# 2) reverse order: b then a (under the old key both orders hit the first artifact, so either order exposes it).
rm -rf "$PYADAMAS_CACHE_DIR"
if build "$WORK/out_b" "$WORK/b/p.py" && build "$WORK/out_a" "$WORK/a/p.py"; then
    got=$(out_of "$WORK/out_a")
    [ "$got" = "$WORK/a/p.py" ] && ok "先 b 再 a：a 仍指向 a/p.py" \
        || bad "先 b 再 a" "$WORK/a/p.py" "$got"
fi

# 3) module cache layer only (NO_PROGCACHE=1): same content, different paths are each correct (core assertion).
build_modcache() { # build_modcache <out> <src>
    local out=$1 src=$2
    PYADAMAS_NO_PROGCACHE=1 "$PA" build -O2 -o "$out" "$src" >"$WORK/build.log" 2>&1 && return 0
    sed -n '1,20p' "$WORK/build.log"
    bad "modcache build $(basename "$(dirname "$src")")" 0 1
    return 1
}
rm -rf "$PYADAMAS_CACHE_DIR"
if build_modcache "$WORK/out_a" "$WORK/a/p.py" && build_modcache "$WORK/out_b" "$WORK/b/p.py"; then
    got=$(out_of "$WORK/out_b")
    [ "$got" = "$WORK/b/p.py" ] && ok "NO_PROGCACHE：再 b 仍是 b/p.py（模块缓存键带路径）" \
        || bad "NO_PROGCACHE 再 b" "$WORK/b/p.py" "$got"
fi
rm -rf "$PYADAMAS_CACHE_DIR"
if build_modcache "$WORK/out_b" "$WORK/b/p.py" && build_modcache "$WORK/out_a" "$WORK/a/p.py"; then
    got=$(out_of "$WORK/out_a")
    [ "$got" = "$WORK/a/p.py" ] && ok "NO_PROGCACHE：反序 a 仍是 a/p.py" \
        || bad "NO_PROGCACHE 反序" "$WORK/a/p.py" "$got"
fi

# 4) imported module: the whole project is copied to proj2; lib.__file__ must follow proj2.
rm -rf "$PYADAMAS_CACHE_DIR"
if build "$WORK/out_p1" "$WORK/proj1/main.py" && build "$WORK/out_p2" "$WORK/proj2/main.py"; then
    want=$(printf '%s\n%s\n2' "$WORK/proj1/main.py" "$WORK/proj1/lib.py")
    got=$(out_of "$WORK/out_p1")
    [ "$got" = "$want" ] && ok "proj1：入口/导入模块 __file__ 都指向 proj1" \
        || bad "proj1 __file__" "$want" "$got"
    want=$(printf '%s\n%s\n2' "$WORK/proj2/main.py" "$WORK/proj2/lib.py")
    got=$(out_of "$WORK/out_p2")
    [ "$got" = "$want" ] && ok "proj2：入口/导入模块 __file__ 都指向 proj2" \
        || bad "proj2 __file__" "$want" "$got"
fi

# 5) rebuilding the same path still hits: both module cache and progcache hit (no performance regression).
rm -rf "$PYADAMAS_CACHE_DIR"
if "$PA" build -O2 -o "$WORK/out_a" "$WORK/a/p.py" >"$WORK/cold.log" 2>&1; then
    PYADAMAS_PROGCACHE_DEBUG=1 "$PA" build -v -O2 -o "$WORK/out_a" "$WORK/a/p.py" \
        >"$WORK/hot.log" 2>&1 || bad "热构建失败" 0 1
    if grep -q 'note: cached module __entry__' "$WORK/hot.log"; then
        ok "同路径二次构建：模块缓存 hit（cached module __entry__）"
    else
        bad "同路径模块缓存 hit" cached "$(grep -c 'cached module' "$WORK/hot.log")"
    fi
    if grep -q 'progcache] hit' "$WORK/hot.log"; then
        ok "同路径二次构建：progcache hit"
    else
        bad "同路径 progcache hit" hit miss
    fi
else
    bad "冷构建" 0 1
fi

# 6) fallback switch: PYADAMAS_INC_PATH=0 returns to the old key -> same content, different paths share one artifact.
#    This only pins 'the old key shape can be restored'; production defaults to the fixed key.
rm -rf "$PYADAMAS_CACHE_DIR"
build_old() { # build_old <out> <src>
    local out=$1 src=$2
    PYADAMAS_INC_PATH=0 PYADAMAS_NO_PROGCACHE=1 "$PA" build -O2 -o "$out" "$src" \
        >"$WORK/build.log" 2>&1 && return 0
    sed -n '1,20p' "$WORK/build.log"
    bad "INC_PATH=0 build" 0 1
    return 1
}
if build_old "$WORK/out_a" "$WORK/a/p.py" && build_old "$WORK/out_b" "$WORK/b/p.py"; then
    got=$(out_of "$WORK/out_b")
    [ "$got" = "$WORK/a/p.py" ] && ok "INC_PATH=0：回退旧键（再 b 命中 a 的产物，旧行为）" \
        || bad "INC_PATH=0 回退" "$WORK/a/p.py" "$got"
fi

# 7) upgrade path: when the cache already has an old-key artifact (written above with INC_PATH=0 and b's old-key entry points at a),
#    building b with the default key must miss the old entry and recompile a correct artifact -- never silently reuse dirty cache.
if build "$WORK/out_b" "$WORK/b/p.py"; then
    got=$(out_of "$WORK/out_b")
    [ "$got" = "$WORK/b/p.py" ] && ok "旧键残留不污染默认键（升级后自动 miss 重编）" \
        || bad "旧键残留污染" "$WORK/b/p.py" "$got"
fi

if [ "$fail" -eq 0 ]; then echo "modcache_path ok"; else echo "modcache_path FAILED"; fi
exit "$fail"
