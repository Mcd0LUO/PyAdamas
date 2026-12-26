#!/bin/bash
# Clean pya compiler cache (modcache)
#
# Usage:
#   bash tools/clean_cache.sh              # default: keep newest 200 progcache entries, newest 100 entry entries
#   bash tools/clean_cache.sh --all        # clear all (next build recompiles everything)
#   bash tools/clean_cache.sh --prog-only  # clear progcache only
#   KEEP_PROG=500 KEEP_ENTRY=200 bash tools/clean_cache.sh
#
# Background: modcache has two parts
#   <module>-v0-<hash>/   module-level cache (.o/.s/manifest/mod.pya interface signatures)
#   progcache/<key>.bin   program-level cache (whole executable)
# Both only grow; measured lead builds accumulated up to 11 GB (56634 .bin files in progcache).
set -u

BUILD=${PYA_BUILD_DIR:-build/lead}
C="${BUILD}/modcache"
KEEP_PROG=${KEEP_PROG:-200}
KEEP_ENTRY=${KEEP_ENTRY:-100}

MODE=${1:-default}

if [ ! -d "$C" ]; then
  echo "找不到缓存目录: $C（用 PYA_BUILD_DIR 指定构建目录，如 build/dev）"
  exit 1
fi

before=$(du -sk "$C" | cut -f1)
echo "缓存目录: $C"
echo "清理前: $(du -sh "$C" | cut -f1)"

case "$MODE" in
  --all)
    # Keep the directory itself, clear its contents
    find "$C" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    ;;
  --prog-only)
    if [ -d "$C/progcache" ]; then
      mapfile -t bins < <(ls -t "$C/progcache"/*.bin 2>/dev/null)
      n=${#bins[@]}
      if [ "$n" -gt "$KEEP_PROG" ]; then
        printf '%s\0' "${bins[@]:$KEEP_PROG}" | xargs -0 -r rm -f
        echo "progcache: $n -> $KEEP_PROG"
      else
        echo "progcache: $n 个，未超上限 $KEEP_PROG，跳过"
      fi
    fi
    ;;
  *)
    # Keep progcache by LRU
    if [ -d "$C/progcache" ]; then
      mapfile -t bins < <(ls -t "$C/progcache"/*.bin 2>/dev/null)
      n=${#bins[@]}
      if [ "$n" -gt "$KEEP_PROG" ]; then
        printf '%s\0' "${bins[@]:$KEEP_PROG}" | xargs -0 -r rm -f
        echo "progcache: $n -> $KEEP_PROG"
      else
        echo "progcache: $n 个，未超上限 $KEEP_PROG"
      fi
    fi
    # Keep entry module cache by LRU (created for every new program compile, lowest reuse)
    cd "$C" || exit 1
    mapfile -t dirs < <(ls -dt _1_1entry_1_1-v0-*/ 2>/dev/null)
    n=${#dirs[@]}
    if [ "$n" -gt "$KEEP_ENTRY" ]; then
      for i in "${!dirs[@]}"; do
        [ "$i" -ge "$KEEP_ENTRY" ] && rm -rf "${dirs[$i]}"
      done
      echo "entry 缓存: $n -> $KEEP_ENTRY"
    else
      echo "entry 缓存: $n 个，未超上限 $KEEP_ENTRY"
    fi
    cd - >/dev/null || true
    ;;
esac

after=$(du -sk "$C" | cut -f1)
echo "清理后: $(du -sh "$C" | cut -f1)  (释放 $(( (before-after)/1024 )) MB)"
