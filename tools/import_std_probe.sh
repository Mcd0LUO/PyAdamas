#!/bin/bash
# import std; 可行性探针（0.729 spike 的可复现最小实验）
#
# 结论见 docs/compile-speed.md §10：GCC 15 + libstdc++ std 模块在 -O3 下
# 对 pyadamas 这种 TU 只省 1–7%（parse 只占 ~16%，BMI 读取/模块语义开销把
# 头文件解析的收益吃掉大半），且 -fmodules-ts 让 ccache 0% 可缓存。
#
# 用法: bash tools/import_std_probe.sh
# 依赖: g++（C++23 + libstdc++ bits/std.cc）、ccache（可缺省）。约 30–60 s。
set -u
GXX=${GXX:-g++}
STD_CC=$(ls /usr/include/c++/*/bits/std.cc 2>/dev/null | tail -1)
STD_COMPAT_CC=$(ls /usr/include/c++/*/bits/std.compat.cc 2>/dev/null | tail -1)
if [ -z "$STD_CC" ]; then echo "SKIP: 找不到 libstdc++ bits/std.cc（需要 GCC 15+）"; exit 0; fi
TMP=$(mktemp -d /tmp/pa-import-probe.XXXXXX)
trap 'rm -rf "$TMP"' EXIT
cd "$TMP" || exit 2
BESTMS=999999
run_twice() {  # run_twice <tag> <cmd...>: 跑两次取最小，输出毫秒
    local tag=$1; shift
    local best=999999 i s e ms
    for i in 1 2; do
        s=$(date +%s%N)
        "$@" > /dev/null 2>&1 || { echo "$tag FAIL"; return 1; }
        e=$(date +%s%N); ms=$(( (e - s) / 1000000 ))
        [ "$ms" -lt "$best" ] && best=$ms
    done
    echo "$best"
}

echo "=== [1] std 模块 BMI（一次性）==="
s=$(date +%s%N)
$GXX -std=c++23 -fmodules-ts -c "$STD_CC" -o std_bmi.o || { echo "FAIL: std BMU 构建失败"; exit 1; }
e=$(date +%s%N); echo "std.gcm 构建: $(( (e-s)/1000000 )) ms, 大小: $(du -h gcm.cache/std.gcm | cut -f1)"
if [ -n "$STD_COMPAT_CC" ]; then
    $GXX -std=c++23 -fmodules-ts -c "$STD_COMPAT_CC" -o std_compat_bmi.o && \
    echo "std.compat.gcm: $(du -h gcm.cache/std.compat.gcm | cut -f1)"
fi

echo '=== [2] 最小 TU: include vs import（-O3 -c）==='
cat > min_inc.cpp <<'EOF'
#include <vector>
#include <string>
int main(){ std::vector<int> v{1,2,3}; std::string s = std::to_string(v.size()); return (int)s.size() > 0 ? 0 : 1; }
EOF
cat > min_imp.cpp <<'EOF'
import std;
int main(){ std::vector<int> v{1,2,3}; std::string s = std::to_string(v.size()); return (int)s.size() > 0 ? 0 : 1; }
EOF
inc_min=$(run_twice inc g++ -std=c++23 -O3 -c min_inc.cpp -o min_inc.o)
imp_min=$(run_twice imp g++ -std=c++23 -fmodules-ts -O3 -c min_imp.cpp -o min_imp.o)
echo "min_inc ${inc_min} ms / min_imp ${imp_min} ms"

echo '=== [3] format 用点实例化（import std 也省不掉）==='
cat > imp_nofmt.cpp <<'EOF'
import std;
int main(){ std::string s = std::to_string(42); return (int)s.size() > 0 ? 0 : 1; }
EOF
cat > imp_fmt.cpp <<'EOF'
import std;
int main(){ std::string s = std::format("{} {}", 1, 2); return (int)s.size() > 0 ? 0 : 1; }
EOF
nofmt=$(run_twice nofmt g++ -std=c++23 -fmodules-ts -O3 -c imp_nofmt.cpp -o imp_nofmt.o)
fmt=$(run_twice fmt g++ -std=c++23 -fmodules-ts -O3 -c imp_fmt.cpp -o imp_fmt.o)
echo "import std 无 format ${nofmt} ms / 含 std::format ${fmt} ms"

echo '=== [4] ccache + -fmodules-ts ==='
if command -v ccache > /dev/null 2>&1; then
    rm -rf cc; CCACHE_DIR=$TMP/cc ccache g++ -std=c++23 -fmodules-ts -O3 -c min_imp.cpp -o min_imp.o > /dev/null 2>&1
    cacheable=$(CCACHE_DIR=$TMP/cc ccache -s 2>/dev/null | grep 'Cacheable calls' | head -1)
    echo "ccache: ${cacheable:-（无统计）}"
else
    echo "ccache: 未安装"
fi

echo '=== [5] 头文件与 import std 的混用（关键坑）==='
for h in cstdint climits cerrno cassert cstdio cstdlib cstring cctype cstddef cmath vector map string format; do
    printf 'import std;\n#include <%s>\nint main(){return 0;}\n' "$h" > mix_after.cpp
    printf '#include <%s>\nimport std;\nint main(){return 0;}\n' "$h" > mix_before.cpp
    if g++ -std=c++23 -fmodules-ts -O1 -c mix_after.cpp -o mix_after.o > /dev/null 2>&1; then after=OK; else after=FAIL; fi
    if g++ -std=c++23 -fmodules-ts -O1 -c mix_before.cpp -o mix_before.o > /dev/null 2>&1; then before=OK; else before=FAIL; fi
    printf '  %-10s after-import=%-4s before-import=%s\n' "$h" "$after" "$before"
done

echo
echo '说明: 本机多租户，绝对毫秒有 ±20% 噪声；结论看量级与相对差。'
echo '「after-import FAIL / before-import OK」= 头必须前置到 import 之前；'
echo 'C++ 头（vector/map/string/format）放 import 之前能编过，但头文件照旧解析（成本照付，等于没收益），迁移时只能删掉。'
