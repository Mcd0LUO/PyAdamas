#!/usr/bin/env bash
# Build and verify the native compiler; no implicit lookup of an old compiler.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 bootstrap/gate.py "$@"
