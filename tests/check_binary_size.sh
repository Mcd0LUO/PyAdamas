#!/usr/bin/env bash
# check_binary_size.sh —— 产物体积回归（0.951 新增）
#
# 为什么需要这道闸：2026-11-30 起，hello 产物从 88 KB 涨到 1.51 MB
# （runtime/rt_core.c 的 g_heaps 因数组首元素带非零初值而落进 .data，
#  每个可执行文件背 1.34 MB 静态零），**10 天内没有任何门禁发现**。
# 体积是可执行文件最基本的可用性指标，必须有硬断言。
#
# 判据用「.data 段大小」而不是总文件大小：
#   - 总大小受运行时实现、调试信息、编译选项影响，噪声大；
#   - .data 是「已初始化数据」—— 它大通常意味着某个大数组被误放进了
#     .data 而不是 .bss（零初始化数据不占文件字节）。这正是那次回归的形态。
#
# 用法：bash tests/check_binary_size.sh [pyadamas二进制路径]
# 退出码：0 通过；1 超限。
set -u

cd "$(dirname "$0")/.." || exit 2

PA="${1:-build/lead/pyadamas}"
if [ ! -x "$PA" ]; then
    echo "check_binary_size: 找不到编译器 $PA（先构建）" >&2
    exit 2
fi

# 阈值：留 2 倍余量。当前实测 hello 产物 ~205 KB、.data ~56 B。
# 一旦 .data 超过 256 KB 就说明又有大数组被塞进了已初始化段。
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
