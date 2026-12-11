#!/bin/sh
# ccache_wrapper.sh —— CMake 编译器 launcher：给 ccache 补上跨 worktree 共享缓存需要的环境（R37b）
#
# 背景与实测见 docs/compile-speed.md §25。R36（§24.4）只做了单 TU 的跨路径验证；
# 本 wrapper 把推荐环境固化成默认构建（CMakeLists.txt 的 PYADAMAS_USE_CCACHE）的一部分：
#   * CCACHE_BASEDIR=<仓库根>：把仓库内绝对路径（-I/-MF/-c/-o 等参数）归一化成 CWD
#     相对路径 → 不同 worktree 的同内容 TU 可复用缓存；
#   * CCACHE_NOHASHDIR=1：不把 CWD 并入哈希（默认构建不带 -g，CWD 不影响产物）；
#   * CCACHE_COMPRESS=true：缓存占用降一个量级（R36：276 个对象 21MB）；
#   * CCACHE_COMPILERCHECK=content：编译器换二进制/升级时按内容区分，避免误命中。
#
# 重要（fail-closed）：本仓库把 build 目录/源码根的绝对路径用 -D 宏编进编译器
# （PYADAMAS_RT_OBJ、PYADAMAS_MODCACHE_DIR、PYADAMAS_STDLIB_DIR ...）。ccache 的
# BASE_DIR 只重写路径类参数，不重写 -D 宏值里的路径。所以跨 worktree：
#   - 直接模式哈希含完整命令行 → 这些 TU 必然 miss；
#   - 预处理模式哈希的是预处理后的源码 → 展开后不含这些路径的 TU 仍会命中
#     （产物逐字节等价，安全）；含路径的 TU miss（正确，不会误命中）。见 §25.4。
#
# 用法：默认由 CMake 的 CMAKE_<C,CXX>_COMPILER_LAUNCHER 指向本脚本；
# 手工调用 = tools/ccache_wrapper.sh <真实编译器> <参数...>。
# 可用 PYADAMAS_CCACHE_BASEDIR 覆盖仓库根（CI 把源码挂到别的路径时用）。
# 用户已显式设置的 CCACHE_* 变量优先，本脚本只补默认值。
set -u

if [ -n "${PYADAMAS_CCACHE_BASEDIR:-}" ]; then
  _pa_base=$PYADAMAS_CCACHE_BASEDIR
else
  # 不 fork 子进程：每个 TU 都要跑一次本脚本，dirname/子 shell 在 231 个 TU 上是
  # 实打实的墙钟。CMake 传的是绝对路径，直接做两次参数展开即可（tools/ 的上一级）。
  _pa_self=$0
  _pa_root=${_pa_self%/*}
  _pa_root=${_pa_root%/*}
  case $_pa_root in
    /?*) _pa_base=$_pa_root ;;
    # 相对路径调用（少见）：退回当前目录。base_dir 只影响归一化范围，宁可少命中，
    # 不会产生错误命中（仓库内绝对路径不会被重写成同一相对形式）。
    *) _pa_base=$PWD ;;
  esac
fi

: "${CCACHE_BASEDIR:=$_pa_base}"
: "${CCACHE_NOHASHDIR:=1}"
: "${CCACHE_COMPRESS:=true}"
: "${CCACHE_COMPILERCHECK:=content}"
export CCACHE_BASEDIR CCACHE_NOHASHDIR CCACHE_COMPRESS CCACHE_COMPILERCHECK

exec ccache "$@"
