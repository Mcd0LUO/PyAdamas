#!/usr/bin/env bash
# tests/modcache_path.sh —— 模块缓存「源路径进键」回归（R32 正确性 P0）
#
# 背景：模块产物 mod.o 内嵌源文件绝对路径 ——
#   * `__file__` 全局（lower/lower.cpp 把 mod.source_path 存成它的值）；
#   * 调试信息 `.Ldbfile: .asciz "<path>"` / `.file 1 "<path>"` / `.loc`。
# 所以**源路径是产物的真实输入**：同内容、不同路径必须各编一份 mod.o。
# 旧键 = 模块名 + 模块版本 + 源码内容哈希 [+ 工具链]，不含路径 → 同内容不同
# 路径共用一份缓存：先 build a/p.py 再 build b/p.py，后者命中前者产物，运行
# 打印 a/p.py（PYADAMAS_NO_PROGCACHE=1 仍复现 ⇒ 缺口在模块缓存这一层）。
#
# 本脚本守的不变量：
#   1) 同缓存目录、同内容不同路径：每个入口的 __file__ 都是自己的路径；
#      正反两个顺序都验（先 a 再 b / 先 b 再 a）；
#   2) 只留模块缓存层（PYADAMAS_NO_PROGCACHE=1）仍各自正确 —— 核心断言；
#   3) 导入模块（import lib）的 __file__ 也跟着项目路径走；
#   4) 两个产物字节不同（路径确实进了产物，progcache 键由 .o 推导因此天然分开）；
#   5) 同路径重复构建仍命中（模块缓存 cached module + progcache hit，性能不回退）；
#   6) PYADAMAS_INC_PATH=0 回退旧键：同内容不同路径命中同一产物（旧行为，仅 A/B）。
#
# 用法：bash tests/modcache_path.sh [pyadamas 路径]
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

# ── 语料：同内容不同目录的入口（同名 p.py）+ 同内容不同目录的项目（含 import）──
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

# 编译一个入口；失败时打印日志前 20 行并记 FAIL。带 progcache 调试输出，
# 便于在用例里断言「不同路径的 progcache 条目没有互相复用」。
build() { # build <out> <src>
    local out=$1 src=$2
    PYADAMAS_PROGCACHE_DEBUG=1 "$PA" build -O2 -o "$out" "$src" >"$WORK/build.log" 2>&1 && return 0
    sed -n '1,20p' "$WORK/build.log"
    bad "build $(basename "$(dirname "$src")")/$(basename "$src")" 0 1
    return 1
}

out_of() { "$1" 2>&1; }

# 1) 默认（progcache 开）：同缓存目录先 a 再 b，各自指向自己的路径。
if build "$WORK/out_a" "$WORK/a/p.py" && build "$WORK/out_b" "$WORK/b/p.py"; then
    got=$(out_of "$WORK/out_a")
    [ "$got" = "$WORK/a/p.py" ] && ok "先 a：__file__ = a/p.py" \
        || bad "先 a" "$WORK/a/p.py" "$got"
    got=$(out_of "$WORK/out_b")
    [ "$got" = "$WORK/b/p.py" ] && ok "再 b：__file__ = b/p.py（progcache 开）" \
        || bad "再 b" "$WORK/b/p.py" "$got"
    # b 的 .o 内嵌 b 路径 ⇒ 与 a 的链接输入不同 ⇒ progcache 必须 miss 并 store，
    # 不能复用 a 的整程序产物。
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

# 2) 反向顺序：先 b 再 a（旧键下会互相命中首份产物，方向都能暴露）。
rm -rf "$PYADAMAS_CACHE_DIR"
if build "$WORK/out_b" "$WORK/b/p.py" && build "$WORK/out_a" "$WORK/a/p.py"; then
    got=$(out_of "$WORK/out_a")
    [ "$got" = "$WORK/a/p.py" ] && ok "先 b 再 a：a 仍指向 a/p.py" \
        || bad "先 b 再 a" "$WORK/a/p.py" "$got"
fi

# 3) 只留模块缓存层（NO_PROGCACHE=1）：同内容不同路径各自正确（核心断言）。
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

# 4) 导入模块：项目整体复制到 proj2，lib.__file__ 必须跟着 proj2。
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

# 5) 同路径重复构建仍命中：模块缓存 + progcache 都 hit（性能不回退）。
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

# 6) 回退开关：PYADAMAS_INC_PATH=0 回到旧键 → 同内容不同路径又共用一份产物。
#    这里只固定「旧键形状可回退」这一事实；生产路径默认是修复后的键。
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

# 7) 升级路径：缓存里已有旧键产物（上面 INC_PATH=0 写下、且 b 的旧键条目内容指向 a）时，
#    默认键构建 b 必须 miss 旧条目并重编出正确产物 —— 不允许静默复用脏缓存。
if build "$WORK/out_b" "$WORK/b/p.py"; then
    got=$(out_of "$WORK/out_b")
    [ "$got" = "$WORK/b/p.py" ] && ok "旧键残留不污染默认键（升级后自动 miss 重编）" \
        || bad "旧键残留污染" "$WORK/b/p.py" "$got"
fi

if [ "$fail" -eq 0 ]; then echo "modcache_path ok"; else echo "modcache_path FAILED"; fi
exit "$fail"
