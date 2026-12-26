#!/usr/bin/env bash
# ccache_setup.sh - inspect, configure, and emit env settings for ccache.
#
# Notes:
#   * Repository default is PYADAMAS_USE_CCACHE=ON (auto-detected).
#   * Recommended settings: max_size=20G, compression=true, hard_link=true.
#   * Cross-filesystem hard links fall back to copy automatically.
#   * Do not enable sloppiness for PCH (-DPYADAMAS_PCH=ON); stale hits risk
#     incorrect builds.
#
# Usage:
#   bash tools/ccache_setup.sh              # read-only health check
#   bash tools/ccache_setup.sh --apply      # write recommended settings
#   bash tools/ccache_setup.sh --stats      # print ccache -s
#   bash tools/ccache_setup.sh --env        # print shell env for CI/worktrees
#   bash tools/ccache_setup.sh --env github # print GitHub Actions env snippet
#   bash tools/ccache_setup.sh -h           # show this help
#
# Exit codes:
#   0  ok
#   1  ccache missing / 2 invalid arg
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
MODE=check
ENV_FMT=shell
while (($#)); do
  case "$1" in
    --apply) MODE=apply; shift ;;
    --stats) MODE=stats; shift ;;
    --env)
      MODE=env; shift ;;
    github|shell)
      ENV_FMT=$1; shift ;;
    -h|--help)
      sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *)
      echo "ccache_setup: 未知参数 '$1'（-h 看用法）" >&2
      exit 2 ;;
  esac
done

if ! command -v ccache >/dev/null 2>&1; then
  echo "ccache_setup: 未找到 ccache（apt install ccache / brew install ccache）" >&2
  exit 1
fi

CACHE_DIR=$(ccache -p 2>/dev/null | sed -n 's/^(default) cache_dir = //p; s/^\s*cache_dir = //p' | head -1)
CACHE_DIR=${CACHE_DIR:-${CCACHE_DIR:-$HOME/.cache/ccache}}

print_stats() {
  ccache -s 2>/dev/null | sed -n '1,14p'
}

case "$MODE" in
  stats)
    print_stats
    exit 0 ;;
  apply)
        # Do not overwrite cache_dir (may point to a persistent volume or CI cache).
    for kv in max_size=20G compression=true hard_link=true inode_cache=true; do
      ccache --set-config="$kv" >/dev/null 2>&1 || { echo "ccache_setup: 设置 $kv 失败" >&2; exit 2; }
    done
    echo "== 已写入推荐配置（${CCACHE_CONFIGPATH:-$HOME/.config/ccache/ccache.conf}）"
    ccache -p 2>/dev/null | grep -E 'cache_dir|max_size|compression =|hard_link|inode_cache'
    exit 0 ;;
  env)
    if [[ "$ENV_FMT" == github ]]; then
      cat <<EOF
      - name: ccache
        uses: actions/cache@v4
        with:
          path: \${{ runner.temp }}/ccache
          key: ccache-\${{ runner.os }}-gcc-\${{ hashFiles('src/**', 'runtime/**', 'CMakeLists.txt') }}
          restore-keys: ccache-\${{ runner.os }}-gcc-
      - name: ccache env
        run: |
          echo "CCACHE_DIR=\${{ runner.temp }}/ccache" >> \$GITHUB_ENV
          echo "CCACHE_BASEDIR=\$GITHUB_WORKSPACE" >> \$GITHUB_ENV
          echo "CCACHE_NOHASHDIR=1" >> \$GITHUB_ENV
          echo "CCACHE_MAXSIZE=20G" >> \$GITHUB_ENV
          echo "CCACHE_COMPRESS=true" >> \$GITHUB_ENV
EOF
    else
      cat <<EOF
# Normalize path hashes so CI and multiple worktrees share cached objects.
export CCACHE_DIR="$CACHE_DIR"
export CCACHE_MAXSIZE=20G
export CCACHE_COMPRESS=true
export CCACHE_BASEDIR="\$PWD"
export CCACHE_NOHASHDIR=1
# Each worktree sets CCACHE_BASEDIR to its own checkout root.
EOF
    fi
    exit 0 ;;
esac

# Default: health check.
CCACHE_VER=$(ccache --version 2>/dev/null | head -1)
echo "== ${CCACHE_VER:-ccache}"
echo "   缓存目录: $CACHE_DIR"
if [[ -d "$CACHE_DIR" ]]; then
  echo "   目录大小: $(du -sh "$CACHE_DIR" 2>/dev/null | cut -f1)"
else
  echo "   目录大小: （尚未创建）"
fi
ccache -p 2>/dev/null | grep -E 'cache_dir|max_size|compression =|hard_link|inode_cache|sloppiness' | sed 's/^/   /'
echo
echo "== 统计"
print_stats | sed 's/^/   /'
echo
echo "== 建议"
echo "   * 本仓库日常构建默认已接线 ccache（CMakeLists.txt PYADAMAS_USE_CCACHE=ON）。"
echo "   * 冷构建无收益；warm clean 重建/切分支/worktree 初始化才受益（§24.1）。"
echo "   * 配置项：bash tools/ccache_setup.sh --apply（max_size/compression/hard_link）。"
echo "   * CI：bash tools/ccache_setup.sh --env github（actions/cache 片段）。"
echo "   * 命中率低先别加大 max_size：看是否跨路径（--env 的 CCACHE_BASEDIR）。"
exit 0
