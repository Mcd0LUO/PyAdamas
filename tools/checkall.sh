#!/usr/bin/env bash
# Build and verify the native compiler; no implicit lookup of an old compiler.
set -euo pipefail
cd "$(dirname "$0")/.."
# On Windows Git Bash, WindowsApps/python3 may be a Microsoft Store stub returning 49.
PY_BIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys' >/dev/null 2>&1; then
    PY_BIN="$cand"
    break
  fi
done
if [ -z "$PY_BIN" ]; then
  echo "no working python3 or python found" >&2
  exit 1
fi
exec "$PY_BIN" bootstrap/gate.py "$@"
