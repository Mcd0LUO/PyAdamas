#!/usr/bin/env bash
# Historical switch scripts are not installation inputs. Use the pinned native seed.
set -euo pipefail
cd "$(dirname "$0")/.."
exec bash bootstrap/bootstrap.sh "$@"
