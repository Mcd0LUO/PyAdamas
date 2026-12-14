#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export CHECKALL_FIXEDPOINT_FRESH=1
exec bash tools/checkall.sh --merge "$@"
