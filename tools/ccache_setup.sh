#!/usr/bin/env bash
# ccache_setup.sh —— 编译器构建缓存（ccache）配置/体检/CI 环境输出（R36）
#
# 背景与实测数据见 docs/compile-speed.md §24（同机 -j8 Release -O2 无 -g）：
#   * 仓库默认 PYADAMAS_USE_CCACHE=ON（自动探测）。warm clean 重建
#     137.7s → 1.5~1.8s（≈75×，只剩链接）；冷构建无惩罚（同窗口配对 +0.4%，噪声内）。
#   * 推荐参数：max_size=20G（0.728 实测 5G 已 99.7% 满）、compression=true
#     （276 个对象只占 ~21MB）、hard_link=true（缓存与构建目录同文件系统时命中
#     走硬链接，实测 1.49s vs 1.54s；跨文件系统 ccache 自动回退为复制）。
#   * 不要为 PCH（-DPYADAMAS_PCH=ON）打开 sloppiness：PCH 编译默认 uncacheable，
#     打开后有陈旧命中的正确性风险，见 docs §22.7/§24.2。
#
# 用法：
#   bash tools/ccache_setup.sh              # 体检（只读）：配置/命中率/缓存大小 + 建议
#   bash tools/ccache_setup.sh --apply      # 写入推荐配置（ccache --set-config）
#   bash tools/ccache_setup.sh --stats      # 只打印 ccache -s
#   bash tools/ccache_setup.sh --env        # 打印 CI / 多 worktree 用环境变量
#   bash tools/ccache_setup.sh --env github # 同上，输出 GitHub Actions 片段
#   bash tools/ccache_setup.sh -h           # 本帮助
#
# 退出码：0 正常；1 ccache 未安装；2 参数错误。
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
    # 只改推荐键，不碰 cache_dir（用户可能已指向持久卷/CI 缓存）。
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
# 多 worktree / CI：让缓存跨 checkout 路径复用（路径哈希归一化）
export CCACHE_DIR="$CACHE_DIR"
export CCACHE_MAXSIZE=20G
export CCACHE_COMPRESS=true
export CCACHE_BASEDIR="\$PWD"
export CCACHE_NOHASHDIR=1
# 说明：同一仓库的多个 git worktree 各自执行上面这段（CCACHE_BASEDIR 取各自
#  checkout 根），命中对方留下的对象；跨机器/跨 job 需把 CCACHE_DIR 持久化。
EOF
    fi
    exit 0 ;;
esac

# ── 默认：体检 ─────────────────────────────────────────────────────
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