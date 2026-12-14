#!/usr/bin/env bash
# Build and verify the native compiler; no implicit lookup of an old compiler.
set -euo pipefail
cd "$(dirname "$0")/.."
build=${PYADAMAS_BUILD_DIR:-build/native}
jobs=${BUILD_JOBS:-8}
mode=merge
plan=0
no_build=0
while (($#)); do
    case "$1" in
        --merge) ;;
        --plan) plan=1 ;;
        --quick|--smoke|--micro) mode=quick ;;
        --light|--no-fixedpoint) mode=light ;;
        --fixedpoint) mode=fixedpoint ;;
        --full) mode=full ;;
        --no-build) no_build=1 ;;
        --base) git rev-parse --verify "$2^{commit}" >/dev/null; shift ;;
        --jobs) jobs=$2; shift ;;
        -h|--help) echo "checkall.sh [--merge | --quick | --light | --fixedpoint | --full] [--jobs N] [--plan] [--no-build]"; exit 0 ;;
        *) echo "Unsupported native gate option: $1 (historical C++ checks: cpp-final)" >&2; exit 2 ;;
    esac
    shift
done
[[ $jobs =~ ^[1-9][0-9]*$ ]] || exit 2
echo "Native gate: $mode; build=$build; jobs=$jobs"
if ((plan)); then
    ((no_build)) || echo "configure + build"
    [[ $mode == fixedpoint ]] || echo "manifest, split order, CTest, bootstrap tests, standalone -O0/-O2"
    [[ $mode == quick || $mode == light ]] || echo "fixed point and standalone guard"
    exit 0
fi
if ((!no_build)); then
    cmake -S . -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release
    cmake --build "$build" -j "$jobs"
fi
build=$(cd "$build" && pwd)
bin=$build/pyadamas
test -x "$bin" && test -f "$build/rt.o" && test -f "$build/bootstrap/build.json" || { echo "Need native CMake build" >&2; exit 2; }
export PYADAMAS_NO_FALLBACK=1
unset PYADAMAS_STAGE0_BIN PYADAMAS_SELFHOST_BIN PYADAMAS_FORCE_STAGE0
if [[ $mode != fixedpoint ]]; then
    bash tests/check_size.sh
    ctest --test-dir "$build" --no-tests=error --output-on-failure
    python3 tests/test_train_splice.py
    python3 bootstrap/test_build.py
    if [[ $mode != quick ]]; then
        python3 bootstrap/check_cases.py "$build" "$jobs"
    fi
    args=(--require-all)
    if [[ $mode == quick ]]; then args=(); fi
    for level in 0 2; do
        python3 tools/selfhost_standalone.py --seed "$bin" --rt-o "$build/rt.o" --jobs "$jobs" \
            --opt "$level" "${args[@]}" --json "$build/coverage-$level.json"
    done
fi
if [[ $mode != light && $mode != quick ]]; then
    args=(--fixedpoint --standalone)
    if [[ $mode == full ]]; then args+=(--full-equiv --no-cache); fi
    if [[ ${CHECKALL_FIXEDPOINT_FRESH:-0} == 1 ]]; then args+=(--no-cache); fi
    export PYADAMAS_STDLIB_DIR="$PWD/stdlib" PYADAMAS_RT_O="$build/rt.o"
    bash tools/bootstrap_fixedpoint2.sh --stage0 "$bin" --rt-o "$build/rt.o" "${args[@]}" --json "$build/fixedpoint.json"
fi
