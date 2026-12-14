#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
build=${PYADAMAS_BUILD_DIR:-build/native}
cmake -S . -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release "$@"
cmake --build "$build" -j "${BUILD_JOBS:-8}"
printf "Native compiler: %s/%s/pyadamas\n" "$PWD" "$build"
