#!/usr/bin/env bash
# build_pch.sh —— PCH 加速冷构建（低并行机 / CI 专用；默认构建不受影响）
#
# 背景（完整数据见 docs/compile-speed.md §16）：
#   PCH（std 头 + 高扇入项目头，CMake -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON）
#   在 J<=5 的 clean build 上净赚（R11 实测 J=5 −14.6%），但 J=8 因 PCH 串行构建
#   + 内存争抢反而 +42%（docs/arch/48-r11-results.md §7）。所以只在低并行环境用。
#   默认构建（PCH=OFF）的编译命令与产物逐字节不变。
#
# 用法：
#   bash tools/build_pch.sh                 # build/pch，-j min(nproc,5)
#   bash tools/build_pch.sh -j 4            # 指定并行度（>6 会警告）
#   bash tools/build_pch.sh build/my-pch    # 指定构建目录
#   bash tools/build_pch.sh -h              # 本帮助
#
# 注意：
#   * PCH 编译对 ccache 100% uncacheable，本脚本默认 -DPYADAMAS_USE_CCACHE=OFF；
#   * pch_project.h 里的项目头一改整份 PCH 失效，需重建（~20-24s；.gch ~200MB）；
#   * 等价 preset：cmake --preset release-pch && cmake --build --preset release-pch。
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
      sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) BUILD="$1"; shift ;;
  esac
done
[[ -n "$BUILD" ]] || BUILD="$ROOT/build/pch"
[[ "$BUILD" = /* ]] || BUILD="$ROOT/$BUILD"
if [[ -z "$JOBS" ]]; then
  JOBS=$(nproc 2>/dev/null || echo 4)
  (( JOBS > 5 )) && JOBS=5
fi
if ! [[ "$JOBS" =~ ^[1-9][0-9]*$ ]]; then
  echo "错误：-j 需要正整数，收到 '$JOBS'" >&2
  exit 2
fi
if (( JOBS > 6 )); then
  echo "警告：J=$JOBS 时 PCH 通常净亏（R11：J=8 +42%）。盈亏平衡并行度约 5.6，建议 -j 4~5。" >&2
fi

echo "== 配置 $BUILD（Release + PCH std+项目头，ccache off）"
cmake -S "$ROOT" -B "$BUILD" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG" \
  -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON -DPYADAMAS_USE_CCACHE=OFF
echo "== 构建（-j $JOBS）"
cmake --build "$BUILD" -j "$JOBS"

# 证明确实接上了 PCH（默认配置应为 0，见 docs/compile-speed.md §16）
if grep -q 'cmake_pch' "$BUILD/build.ninja"; then
  echo "== PCH 已接线：$(grep -c 'cmake_pch' "$BUILD/build.ninja") 条构建边引用 PCH"
else
  echo "== 错误：build.ninja 里没有 cmake_pch（PCH 未生效）" >&2
  exit 1
fi
