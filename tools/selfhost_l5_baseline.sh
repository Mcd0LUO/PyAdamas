#!/usr/bin/env bash
# Thin shell wrapper for L5 baseline checks (see selfhost_splice.py l5base).
# Usage: bash tools/selfhost_l5_baseline.sh [--canonical] [--check-diff]
# Exit codes: 0 pass, 1 diff, 2 env/splice failure.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$ROOT/tools/selfhost_splice.py" l5base "$@"
