#!/usr/bin/env bash
# sync-server.sh —— 把当前 checkout 同步到一台远端开发机（rsync over ssh）。
#
# **用途**：当主力机器与跑测试的机器不是同一台时，用它把源码同步过去。
# rsync 必须排除构建产物 —— 本地 build/ 可能有好几 GB，传上去既慢，又会让远端
# 直接用**本地工具链**编出来的中间产物（两台机器 gcc 版本不同），那是错的
# 对象文件，链接出来的东西不可信。
#
# 用法（目标没有默认值，必须显式给 —— 仓库不内置任何人的服务器地址）：
#   PYADAMAS_SYNC_TARGET=user@host:/path tools/sync-server.sh            # 推送到远端
#   PYADAMAS_SYNC_TARGET=... tools/sync-server.sh --dry-run              # 只列出会传什么
#   PYADAMAS_SYNC_TARGET=... tools/sync-server.sh --pull                 # 反向拉回本地
#   PYADAMAS_SYNC_TARGET=... tools/sync-server.sh --build                # 推送后远端增量构建
#
# 可选环境变量：
#   PYADAMAS_SYNC_TARGET  必填，user@host:/path
#   PYADAMAS_SYNC_KEY     可选，ssh 私钥路径（默认交给 ssh-agent / ~/.ssh/config）
#   PYADAMAS_SYNC_PORT    可选，ssh 端口
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1

TARGET=${PYADAMAS_SYNC_TARGET:-}
if [ -z "$TARGET" ]; then
    echo "error: PYADAMAS_SYNC_TARGET is not set" >&2
    echo "       usage: PYADAMAS_SYNC_TARGET=user@host:/path $0 [--dry-run|--pull|--build]" >&2
    exit 2
fi
# 私钥不内置任何人：显式给 PYADAMAS_SYNC_KEY，否则交给 ssh-agent / ~/.ssh/config。
KEY=${PYADAMAS_SYNC_KEY:-}
SSH_OPTS="-o BatchMode=yes -o StrictHostKeyChecking=accept-new"
[ -n "$KEY" ] && SSH_OPTS="-i $KEY $SSH_OPTS"
[ -n "${PYADAMAS_SYNC_PORT:-}" ] && SSH_OPTS="-p $PYADAMAS_SYNC_PORT $SSH_OPTS"
SSH="ssh $SSH_OPTS"

MODE=${1:-push}
DRY=""
case "$MODE" in
    --dry-run) DRY="--dry-run"; MODE=push ;;
    --pull) MODE=pull ;;
    --build) MODE=build ;;
    push|pull|build) ;;
    *) echo "用法: $0 [--dry-run|--pull|--build]" >&2; exit 2 ;;
esac

# **排除清单**：构建产物、缓存、测试临时文件一律不传。
# 服务器要用自己的 gcc 15 重新编，绝不能拿本地 gcc 14 的 .o。
EXCLUDES=(
    --exclude 'build/'            # 本地构建目录（3GB）
    --exclude 'build*/'           # build/asan、build/nocet 等
    --exclude 'modcache/'         # 编译产物缓存
    --exclude '*.o'
    --exclude '*.a'
    --exclude '*.so'
    --exclude 'prog.tmp'          # run_tests.sh 的临时产物
    --exclude 'out.txt'
    --exclude 'exp.txt'
    --exclude '*.log'
    --exclude '__pycache__/'
    --exclude '.cache/'
    --exclude 'a.out'
    # 编辑器/系统噪音
    --exclude '.vscode/'
    --exclude '.idea/'
    --exclude '*~'
)

sync_push() {
    echo "==> 推送 $ROOT/  ->  $TARGET"
    rsync -az --delete $DRY "${EXCLUDES[@]}" -e "$SSH" "$ROOT/" "$TARGET"
}

sync_pull() {
    echo "==> 拉回 $TARGET  ->  $ROOT/"
    # 反向也排除，避免把服务器的 build/ 拉回来覆盖本地
    rsync -az --delete $DRY "${EXCLUDES[@]}" -e "$SSH" "$TARGET" "$ROOT/"
}

case "$MODE" in
    push) sync_push ;;
    pull) sync_pull ;;
    build)
        sync_push
        echo "==> 服务器增量构建 + difftest"
        $SSH "${TARGET%%:*}" "cd ${TARGET#*:} && cmake --build build/release -j32 2>&1 | tail -2 && bash tools/difftest.sh build/release/pyadamas 2>&1 | tail -2"
        ;;
esac
