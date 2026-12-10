#!/usr/bin/env bash
# build_fast.sh —— 编译时间优先的 Release 构建（-O2；默认构建仍 -O3，默认产物行为不变）
#
# 背景（完整数据见 docs/compile-speed.md §17）：
#   仓库默认构建（AGENTS.md 的 `-DCMAKE_BUILD_TYPE=Release`）用 CMake 默认 -O3；
#   降到 -O2 后 clean build 实测省 8~12%（J=8；J=5 约 15%），编译器自身
#   吞吐与 -O3 无 >2% 差异、生成程序输出逐字节一致（R16 实测，见 §17）。
#   适合：CI 冷构建、低并行机、只跑功能闸门的场景。日常开发/发版产物请继续
#   用默认 -O3（或配合 ccache 增量）。
#
# 用法：
#   bash tools/build_fast.sh                 # build/release-o2，-j min(nproc,8)
#   bash tools/build_fast.sh -j 5            # 指定并行度
#   bash tools/build_fast.sh build/my-fast   # 指定构建目录
#   bash tools/build_fast.sh -h              # 本帮助
#
# 等价 preset：
#   cmake --preset release-o2 && cmake --build --preset release-o2
#
# 注意：
#   * 本脚本不强制关 ccache（-O2 的编译命令与 ccache 兼容，命中只是更快）；
#     §17 的 clean build 数字是 ccache 关的口径。
#   * 只改 C++ TU 的 -O 级别；runtime C 部件与生成程序的代码不变。
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
BUILD=""
JOBS=""
while (($#)); do
  case "$1" in
    -j)
      JOBS="${2:-}"
      shift
      (($#)) && shift
      ;;
    -j*) JOBS="${1#-j}"; shift ;;
    -h|--help)
      sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) BUILD="$1"; shift ;;
  esac
done
[[ -n "$BUILD" ]] || BUILD="$ROOT/build/release-o2"
[[ "$BUILD" = /* ]] || BUILD="$ROOT/$BUILD"
if [[ -z "$JOBS" ]]; then
  JOBS=$(nproc 2>/dev/null || echo 4)
  (( JOBS > 8 )) && JOBS=8
fi
if ! [[ "$JOBS" =~ ^[1-9][0-9]*$ ]]; then
  echo "错误：-j 需要正整数，收到 '$JOBS'" >&2
  exit 2
fi

echo "== 配置 $BUILD（Release -O2，编译时间优先）"
cmake -S "$ROOT" -B "$BUILD" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG"
echo "== 构建（-j $JOBS）"
cmake --build "$BUILD" -j "$JOBS"

# 确认 -O 级别真的生效（默认构建不应走这里；见 docs/compile-speed.md §17）
FLAGS=$(grep -m1 '^CMAKE_CXX_FLAGS_RELEASE:' "$BUILD/CMakeCache.txt" | cut -d= -f2-)
if [[ "$FLAGS" != *-O2* ]]; then
  echo "== 错误：CMAKE_CXX_FLAGS_RELEASE 不是 -O2（实际：'$FLAGS'）" >&2
  exit 1
fi
echo "== 完成：$BUILD/pyadamas（CMAKE_CXX_FLAGS_RELEASE='$FLAGS'）"