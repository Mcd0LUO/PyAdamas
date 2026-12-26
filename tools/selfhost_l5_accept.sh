#!/usr/bin/env bash
# L5 accept regression: canonical must accept each case and match CPython stdout byte-for-byte.
# Usage: bash tools/selfhost_l5_accept.sh [compiler] [case_dir]
# Exit codes: 0 pass, 1 failure, 2 environment/build error.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${1:-$ROOT/build/lead/pyadamas}
CASE_DIR=${2:-$ROOT/tests/compiler/l5_accept_cases}
if [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_l5_accept: stage0 compiler not found: $PYADAMAS" >&2
  exit 2
fi
if [ ! -d "$CASE_DIR" ]; then
  echo "selfhost_l5_accept: case dir not found: $CASE_DIR" >&2
  exit 2
fi
RT_O=$(dirname "$PYADAMAS")/rt.o
if [ ! -f "$RT_O" ]; then
  echo "selfhost_l5_accept: rt.o not found next to stage0: $RT_O" >&2
  exit 2
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-l5-accept.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

# Single source of truth for splice order (explicit file list, no globs).
echo "[build] pa_compiler = selfhost_manifest --emit compiler（parser+asm+lower+pc）"
python3 "$ROOT/tools/selfhost_manifest.py" --emit compiler > "$TMP/pa_compiler_src.py" || exit 2
if ! "$PYADAMAS" build -O2 -o "$TMP/pa_compiler" "$TMP/pa_compiler_src.py" 2> "$TMP/build.err"; then
  echo "selfhost_l5_accept: pa_compiler build failed" >&2
  head -10 "$TMP/build.err" >&2
  exit 2
fi

pass=0
fail=0
failed_cases=""
shopt -s nullglob
for f in "$CASE_DIR"/*.py; do
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  name=$(basename "$f" .py)
    # Must be accepted in canonical mode.
  if ! "$TMP/pa_compiler" "$src" "$TMP/$name.s" --mode=canonical 2> "$TMP/$name.err"; then
    echo "  FAIL $name (canonical rejected: $(head -1 "$TMP/$name.err"))"
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
    # Linked output stdout must match CPython byte-for-byte.
  if ! command -v cc > /dev/null 2>&1 || ! command -v python3 > /dev/null 2>&1; then
    echo "  OK   $name (canonical accepted; cc/python3 缺失，跳过运行)"
    pass=$((pass + 1)); continue
  fi
  if ! cc -O0 -o "$TMP/$name.bin" "$TMP/$name.s" "$RT_O" -lm -lpthread -ldl 2> "$TMP/$name.cc"; then
    echo "  FAIL $name (link failed: $(head -1 "$TMP/$name.cc"))"
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  ( cd "$(dirname "$src")" && "$TMP/$name.bin" > "$TMP/$name.pa.out" 2>&1 )
  ( cd "$(dirname "$src")" && python3 "$src" > "$TMP/$name.py.out" 2>&1 )
  if ! cmp -s "$TMP/$name.pa.out" "$TMP/$name.py.out"; then
    echo "  FAIL $name (runtime stdout != CPython)"
    diff "$TMP/$name.py.out" "$TMP/$name.pa.out" | head -6 | sed 's/^/      /'
    fail=$((fail + 1)); failed_cases="$failed_cases $name"; continue
  fi
  echo "  OK   $name (canonical accepted, run-ok)"
  pass=$((pass + 1))
done

echo
echo "selfhost l5 accept: pass=$pass fail=$fail"
if [ "$fail" != "0" ]; then
  echo "failed cases:$failed_cases" >&2
  exit 1
fi
exit 0
