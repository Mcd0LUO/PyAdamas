#!/usr/bin/env bash
# 自举缺口审计（docs/archive/self-hosting.md §1 的可复现版本）。
#
# 用法：bash tools/selfhost_audit.sh [pyadamas 路径]（默认 build/lead/pyadamas）
# 输出：三类语料的可检查/可编译率 + tools 语料的错误聚类。
# 口径：check 只到类型检查；build 会走降级/代码生成（更接近「真的能编」）。
set -u
PA=${1:-build/lead/pyadamas}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 2
[ -x "$PA" ] || { echo "no pyadamas at $PA" >&2; exit 2; }
tmp=$(mktemp -d) || exit 2
trap 'rm -rf "$tmp"' EXIT

check_list() { # $1=名字; 其余=文件; 失败清单写 $tmp/$1.fail
    local name=$1; shift
    local total=0 bad=0 f
    : > "$tmp/$name.fail"
    for f in "$@"; do
        total=$((total+1))
        if ! "$PA" check "$f" >/dev/null 2>>"$tmp/$name.err"; then
            bad=$((bad+1)); echo "$f" >> "$tmp/$name.fail"
        fi
    done
    printf '%-16s %3d files   check %3d/%3d  %s\n' "$name" "$total" \
        "$((total-bad))" "$total" "$([ "$bad" -eq 0 ] && echo OK || echo "$bad FAIL")"
}

echo '== 自举审计：pyadamas 语料 =='
echo "compiler: $PA"
check_list stdlib    stdlib/*.py stdlib/collections/*.py
check_list tests_run tests/run/*.py
check_list tools     tools/*.py

# tools 是真实 Python 工具语料：额外统计 build（降级+代码生成）通过率。
build_ok=0 build_bad=0
: > "$tmp/tools.buildfail"
for f in tools/*.py; do
    if "$PA" build -o "$tmp/tool.out" "$f" >/dev/null 2>>"$tmp/tools.build.err"; then
        build_ok=$((build_ok+1))
    else
        build_bad=$((build_bad+1)); echo "$f" >> "$tmp/tools.buildfail"
    fi
done
printf '%-16s %3d files   build %3d/%3d  %s\n' tools "$((build_ok+build_bad))" \
    "$build_ok" "$((build_ok+build_bad))" "$([ "$build_bad" -eq 0 ] && echo OK || echo "$build_bad FAIL")"

echo
echo '== tools 语料 check 错误聚类（归一化 top 12）=='
grep -h 'error:' "$tmp/tools.err" 2>/dev/null \
    | sed -E 's/.*error: //; s/\x27[^\x27]*\x27/X/g; s/[0-9]+/N/g' \
    | sort | uniq -c | sort -rn | head -12
echo
echo '== tools build 失败文件 =='
sed 's/^/  /' "$tmp/tools.buildfail"
echo
echo '== tests/run check 失败文件（应只有已知 check 假阴性）=='
sed 's/^/  /' "$tmp/tests_run.fail"