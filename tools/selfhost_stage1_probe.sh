#!/usr/bin/env bash
# Thin shell wrapper for the frontend milestone probe (see matching .py file).
# Exit codes: 0 probe ok and baseline matched, 1 baseline diff, 2 env/build error.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$ROOT/tools/selfhost_stage1_probe.py" "$@"
