#!/usr/bin/env bash
# sync-server.sh -- sync the current checkout to a remote dev machine (rsync over ssh).
#
# **Purpose**: when the main machine and the test machine differ, use this to sync sources over.
# rsync must exclude build output -- a local build/ can be several GB, slow to transfer, and would let the
# remote machine use intermediate artifacts built by the local toolchain (different gcc versions on the two
# machines), producing wrong object files and untrustworthy links.
#
# Usage (the target has no default and must be given explicitly -- the repo embeds nobody's server address):
#   PYADAMAS_SYNC_TARGET=user@host:/path tools/sync-server.sh            # push to remote
#   PYADAMAS_SYNC_TARGET=... tools/sync-server.sh --dry-run              # list what would be sent
#   PYADAMAS_SYNC_TARGET=... tools/sync-server.sh --pull                 # pull back to local
#   PYADAMAS_SYNC_TARGET=... tools/sync-server.sh --build                # push then incremental build remotely
#
# Optional env vars:
#   PYADAMAS_SYNC_TARGET  required, user@host:/path
#   PYADAMAS_SYNC_KEY     optional, ssh private key path (default: ssh-agent / ~/.ssh/config)
#   PYADAMAS_SYNC_PORT    optional, ssh port
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1

TARGET=${PYADAMAS_SYNC_TARGET:-}
if [ -z "$TARGET" ]; then
    echo "error: PYADAMAS_SYNC_TARGET is not set" >&2
    echo "       usage: PYADAMAS_SYNC_TARGET=user@host:/path $0 [--dry-run|--pull|--build]" >&2
    exit 2
fi
# No private key is embedded: pass PYADAMAS_SYNC_KEY explicitly, otherwise rely on ssh-agent / ~/.ssh/config.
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

# **Exclusion list**: never transfer build output, caches, or test temp files.
# The server rebuilds with its own gcc 15; never reuse local gcc 14 .o files.
EXCLUDES=(
    --exclude 'build/'            # local build directory (3GB)
    --exclude 'build*/'           # build/asan, build/nocet, etc.
    --exclude 'modcache/'         # compiled output cache
    --exclude '*.o'
    --exclude '*.a'
    --exclude '*.so'
    --exclude 'prog.tmp'          # temp output of run_tests.sh
    --exclude 'out.txt'
    --exclude 'exp.txt'
    --exclude '*.log'
    --exclude '__pycache__/'
    --exclude '.cache/'
    --exclude 'a.out'
    # editor/system noise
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
    # Exclude on pull too, to avoid pulling the server's build/ over the local one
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
