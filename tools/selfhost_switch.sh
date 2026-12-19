#!/usr/bin/env bash
# Compatibility entry; there is no secondary compiler to switch to.
set -euo pipefail
cd "$(dirname "$0")/.."
case ${1:---help} in
    --build) shift; exec bash bootstrap/bootstrap.sh "$@" ;;
    --verify) shift; exec bash tools/checkall.sh --merge "$@" ;;
    --help|-h) echo "Native compiler: --build [CMake options] or --verify [checkall options]" ;;
    *) echo "The C++ driver is archived at cpp-final. Use bootstrap/bootstrap.sh; rollback is not automatic." >&2; exit 2 ;;
esac
