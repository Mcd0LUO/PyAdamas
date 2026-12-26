#!/bin/sh
# ccache_wrapper.sh -- CMake compiler launcher: supplies the environment ccache needs for a cache shared across worktrees.
#
# Background and measurements: see the old build notes (removed; only single-TU cross-path validation was done).
# This wrapper bakes the recommended environment into the default build (PYADAMAS_USE_CCACHE in CMakeLists.txt):
#   * CCACHE_BASEDIR=<repo root>: normalize in-repo absolute paths (-I/-MF/-c/-o arguments) to CWD-relative
#     paths -> same-content TUs in different worktrees can reuse the cache;
#   * CCACHE_NOHASHDIR=1: do not hash CWD (default builds do not use -g, so CWD does not affect output);
#   * CCACHE_COMPRESS=true: cuts cache size by an order of magnitude (276 objects, 21MB);
#   * CCACHE_COMPILERCHECK=content: distinguish compiler binary changes/upgrades by content to avoid false hits.
#
# Important (fail-closed): ccache BASE_DIR only rewrites path-like arguments (-I/-MF/-c/-o ...), not absolute
# paths embedded in -D macro values. At the time this was introduced, the build dir/source root paths were
# compiled into the compiler via -D macros (rt.o/modcache/stdlib etc., 7 of them), so 12 TUs always missed
# across worktrees. After converging those paths into 1 configure_file-generated TU, compile commands contain
# no build/source absolute paths: across worktrees everything except the generated TU is a direct hit, and the
# generated TU still misses.
#
# Usage: by default CMake's CMAKE_<C,CXX>_COMPILER_LAUNCHER points to this script;
# manual invocation = tools/ccache_wrapper.sh <real compiler> <args...>.
# PYADAMAS_CCACHE_BASEDIR can override the repo root (for CI mounting sources elsewhere).
# CCACHE_* variables already set explicitly by the user take precedence; this script only fills defaults.
set -u

if [ -n "${PYADAMAS_CCACHE_BASEDIR:-}" ]; then
  _pa_base=$PYADAMAS_CCACHE_BASEDIR
else
  # Do not fork a subprocess: this script runs once per TU, and dirname/subshell on 231 TUs is real wall time.
  # CMake passes absolute paths; two parameter expansions suffice (parent of tools/).
  _pa_self=$0
  _pa_root=${_pa_self%/*}
  _pa_root=${_pa_root%/*}
  case $_pa_root in
    /?*) _pa_base=$_pa_root ;;
    # Relative-path invocation (rare): fall back to the current dir. base_dir only affects the normalization scope;
    # prefer fewer hits over false hits (in-repo absolute paths are never rewritten to the same relative form).
    *) _pa_base=$PWD ;;
  esac
fi

: "${CCACHE_BASEDIR:=$_pa_base}"
: "${CCACHE_NOHASHDIR:=1}"
: "${CCACHE_COMPRESS:=true}"
: "${CCACHE_COMPILERCHECK:=content}"
export CCACHE_BASEDIR CCACHE_NOHASHDIR CCACHE_COMPRESS CCACHE_COMPILERCHECK

exec ccache "$@"
