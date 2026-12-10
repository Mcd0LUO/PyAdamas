#!/usr/bin/env bash
# build_pch.sh —— PCH 加速冷构建（冷构建 / CI 专用，J<=8 净赚；默认构建不受影响）
#
# 背景（完整数据见 docs/compile-speed.md §20，R21 复评；§16 的旧口径见下）：
#   PCH（std 头 + 高扇入项目头，CMake -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON）
#   在默认「-O2 无 -g」口径下于 J=8 也净赚：R21 同窗口配对 clean build 墙钟
#   −3.3% / −4.9%（两轮），223 个 C++ TU 合计 CPU·s −7.8% / −9.6%，PCH 自身
#   构建约 +15~18 s 墙钟（可被并行的 runtime C 编译部分掩盖）。
#   R11 在 -g -O3 口径下测得的「J=8 +42%、盈亏平衡并行度 ≈5.6」已被 R21 推翻：
#   去掉 -g 后单 TU 的 GGC 内存约 400–650 MB（不再叠加调试信息），PCH 串行构建
#   成本也只剩 ~7 CPU·s，J=8 的净亏不再成立。默认构建（PCH=OFF）不变。
#
# 用法：
#   bash tools/build_pch.sh                 # build/pch，-j min(nproc,8)
#   bash tools/build_pch.sh -j 5            # 指定并行度（>8 会警告：未实测）
#   bash tools/build_pch.sh build/my-pch    # 指定构建目录
#   bash tools/build_pch.sh -h              # 本帮助
#
# 注意：
#   * PCH 编译对 ccache 100% uncacheable，本脚本默认 -DPYADAMAS_USE_CCACHE=OFF；
#   * pch_project.h 里的项目头一改整份 PCH 失效，需重建（-O2 无 -g 口径约 15~18s 墙钟 /
#     ~7 CPU·s；.gch 约 176MB）；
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
      sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) BUILD="$1"; shift ;;
  esac
done
[[ -n "$BUILD" ]] || BUILD="$ROOT/build/pch"
[[ "$BUILD" = /* ]] || BUILD="$ROOT/$BUILD"
if [[ -z "$JOBS" ]]; then
  JOBS=$(nproc 2>/dev/null || echo 4)
  (( JOBS > 8 )) && JOBS=8
fi
if ! [[ "$JOBS" =~ ^[1-9][0-9]*$ ]]; then
  echo "错误：-j 需要正整数，收到 '$JOBS'" >&2
  exit 2
fi
if (( JOBS > 8 )); then
  echo "警告：J=$JOBS 时 PCH 收益未实测（R21 只测到 J=8：墙钟 −3.3%~−4.9%）；J=8 及以下为正收益。" >&2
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
