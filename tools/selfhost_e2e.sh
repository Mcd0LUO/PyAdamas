#!/usr/bin/env bash
# tools/selfhost_e2e.sh - end-to-end parity for the self-hosted compiler (lexer -> parser -> lower -> x86-64 asm -> link and run)
#
# Flow:
# 1) Source splice (amalgamation; explicit file list after the split): selfhost/parser.py (with built-in lexer, trailing main dropped)
#      + selfhost/asm_parse.py + asm_analysis.py + asm_emit.py + asm.py (trailing main dropped)
#      + lower_base.py + lower_expr.py + lower_stmt.py + pa_compiler.py
#      -> single file; the reference compiler builds the pa_compiler binary (it remains the only builder).
# Default is the native backend (self-contained .s, linkable directly with cc); the canonical chain
#      (AST -> lower.py -> reference IR -> asm.py) is handled by tools/selfhost_asm_diff.sh --canonical.
#   2) Per case: pa_compiler emits .s (--stats prints per-stage timings) -> cc -O0 assemble+link -> run;
#      stdout and exit code are compared byte/value-exact against CPython 3; two emissions are also
#      checked byte-identical (determinism).
#      By default a cross-check builds the same pa source with the reference compiler and runs it; output
#      must also equal CPython (proves the case is valid pa; disable with SELFHOST_E2E_STAGE0=0).
# Links against the reference runtime (rt.o next to the reference pyadamas binary):
#      the native backend calls exported runtime symbols pa_str_*/pa_list_*/pa_print_* directly.
#   3) Negative cases (tests/compiler/e2e_neg_cases/): must exit 2, print "pa_compiler:" on stderr, and
#      produce no .s (fail-closed: unsupported constructs never emit asm silently).
#   4) Summary: pass table + per-stage timings (parse/lower/emit) plus cc/run timings.
#
# Usage: bash tools/selfhost_e2e.sh [pyadamas] [case_glob]
#   default pyadamas=build/lead/pyadamas, case=tests/compiler/e2e_cases/*.py
# Exit codes: 0 all passed; 1 failures; 2 missing environment.
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${1:-$ROOT/build/lead/pyadamas}
CASE_GLOB=${2:-$ROOT/tests/compiler/e2e_cases/*.py}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/selfhost-e2e.XXXXXX") || exit 2
trap 'rm -rf "$TMP"' EXIT

if [ ! -x "$PYADAMAS" ]; then
  echo "selfhost_e2e: stage0 compiler not found: $PYADAMAS" >&2
  exit 2
fi
for tool in cc python3 awk; do
  if ! command -v "$tool" > /dev/null 2>&1; then
    echo "selfhost_e2e: missing tool: $tool" >&2
    exit 2
  fi
done

# The native backend calls exported reference runtime symbols (str/list/float print).
# rt.o sits next to the reference compiler (build/lead/rt.o); override with SELFHOST_E2E_RT_O.
RT_O=${SELFHOST_E2E_RT_O:-$(dirname "$PYADAMAS")/rt.o}
if [ ! -f "$RT_O" ]; then
  echo "selfhost_e2e: runtime object not found: $RT_O" >&2
  echo "  (expected next to the stage0 compiler; set SELFHOST_E2E_RT_O=... to override)" >&2
  exit 2
fi

# ---- 1) amalgamation + build pa_compiler ----
# lower is now part of the single binary too (canonical chain: AST -> faithful reference IR -> asm);
# asm and lower are split into multiple parts, spliced below via an explicit file list (no globs).
# The only source of splice order is tools/selfhost_manifest.py (explicit file list, no globs).
echo "[build] pa compiler = selfhost_manifest --emit compiler（parser+asm+lower+pc）"
python3 "$ROOT/tools/selfhost_manifest.py" --emit compiler > "$TMP/pa_compiler_src.py" || exit 2
if ! "$PYADAMAS" build -O2 -o "$TMP/pa_compiler" "$TMP/pa_compiler_src.py" 2> "$TMP/build.err"; then
  echo "selfhost_e2e: pa_compiler build failed:" >&2
  head -20 "$TMP/build.err" >&2
  exit 1
fi
src_lines=$(wc -l < "$TMP/pa_compiler_src.py")
echo "[build] ok ($src_lines lines amalgamated)"
echo

# ---- 2) per-case ----
pass=0
fail=0
skip=0
failed_cases=""
tot_parse=0
tot_lower=0
tot_emit=0
tot_cc=0
tot_run=0

printf "%-22s %-6s %9s %9s %9s %8s %8s\n" "case" "result" "parse_us" "lower_us" "emit_us" "cc_ms" "run_ms"
shopt -s nullglob
for f in $CASE_GLOB; do
  name=$(basename "$f")
  src=$(cd "$(dirname "$f")" && pwd)/$(basename "$f")
  rm -f "$TMP/case.s" "$TMP/case.s2" "$TMP/case.bin"

  # 2a) compile (frontend + lower + emit)
  if ! "$TMP/pa_compiler" "$src" "$TMP/case.s" --stats 2> "$TMP/case.stats"; then
    echo "  FAIL $name (compiler: $(grep -v '^stats' "$TMP/case.stats" | head -1))"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  stats=$(cat "$TMP/case.stats")
  parse_us=$(echo "$stats" | sed -n 's/.*parse_us=\([0-9]*\).*/\1/p')
  lower_us=$(echo "$stats" | sed -n 's/.*lower_us=\([0-9]*\).*/\1/p')
  emit_us=$(echo "$stats" | sed -n 's/.*emit_us=\([0-9]*\).*/\1/p')

  # 2b) determinism: a second emission must be byte-identical
  "$TMP/pa_compiler" "$src" "$TMP/case.s2" 2> /dev/null
  if ! cmp -s "$TMP/case.s" "$TMP/case.s2"; then
    echo "  FAIL $name (emitter not deterministic)"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi

  # 2c) assemble + link (cc -O0, same level as reference -O0)
  t0=$(date +%s%N)
  if ! cc -O0 -o "$TMP/case.bin" "$TMP/case.s" "$RT_O" -lm -lpthread -ldl 2> "$TMP/cc.err"; then
    echo "  FAIL $name (cc: $(head -1 "$TMP/cc.err"))"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  cc_ms=$(( ($(date +%s%N) - t0) / 1000000 ))

  # 2d) run + byte-compare against CPython (stdout and exit code)
  t0=$(date +%s%N)
  ( cd "$TMP" && "$TMP/case.bin" > "$TMP/act.txt" 2> "$TMP/act.err" )
  got_rc=$?
  run_ms=$(( ($(date +%s%N) - t0) / 1000000 ))
  python3 "$src" > "$TMP/exp.txt" 2> "$TMP/exp.err"
  ref_rc=$?
  if ! cmp -s "$TMP/act.txt" "$TMP/exp.txt"; then
    echo "  FAIL $name (output differs from CPython):"
    diff -u "$TMP/exp.txt" "$TMP/act.txt" | head -10 | sed 's/^/      /'
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi
  if [ "$got_rc" != "$ref_rc" ]; then
    echo "  FAIL $name (exit code $got_rc != CPython $ref_rc)"
    fail=$((fail + 1))
    failed_cases="$failed_cases $name"
    continue
  fi

  # 2e) reference cross-check: building and running the same source with the reference compiler must also equal CPython (the case is valid pa)
  if [ "${SELFHOST_E2E_STAGE0:-1}" = "1" ]; then
    if ! "$PYADAMAS" build -O0 -o "$TMP/case.ref" "$src" 2> "$TMP/refbuild.err"; then
      echo "  FAIL $name (stage0 rejects this pa source: $(head -1 "$TMP/refbuild.err"))"
      fail=$((fail + 1))
      failed_cases="$failed_cases $name"
      continue
    fi
    ( cd "$TMP" && "$TMP/case.ref" > "$TMP/ref.txt" 2> /dev/null )
    if ! cmp -s "$TMP/ref.txt" "$TMP/exp.txt"; then
      echo "  FAIL $name (stage0 output differs from CPython)"
      fail=$((fail + 1))
      failed_cases="$failed_cases $name"
      continue
    fi
  fi

  printf "%-22s %-6s %8sus %8sus %8sus %7sms %7sms\n" "$name" "OK" "$parse_us" "$lower_us" "$emit_us" "$cc_ms" "$run_ms"
  pass=$((pass + 1))
  tot_parse=$((tot_parse + parse_us))
  tot_lower=$((tot_lower + lower_us))
  tot_emit=$((tot_emit + emit_us))
  tot_cc=$((tot_cc + cc_ms))
  tot_run=$((tot_run + run_ms))
done

# ---- 3) negatives: unsupported constructs must fail closed (exit 2, stderr message, no .s) ----
neg_pass=0
neg_fail=0
neg_failed=""
NEG_DIR="$ROOT/tests/compiler/e2e_neg_cases"
if [ -d "$NEG_DIR" ]; then
  for f in "$NEG_DIR"/*.py; do
    name=$(basename "$f")
    rm -f "$TMP/neg.s"
    "$TMP/pa_compiler" "$f" "$TMP/neg.s" 2> "$TMP/neg.err"
    neg_rc=$?
    if [ "$neg_rc" != "2" ]; then
      echo "  FAIL neg $name (exit $neg_rc, expected 2)" >&2
      neg_fail=$((neg_fail + 1))
      neg_failed="$neg_failed $name"
      continue
    fi
    if [ -s "$TMP/neg.s" ]; then
      echo "  FAIL neg $name (produced output asm but reported unsupported)" >&2
      neg_fail=$((neg_fail + 1))
      neg_failed="$neg_failed $name"
      continue
    fi
    if ! grep -q '^pa_compiler: ' "$TMP/neg.err"; then
      echo "  FAIL neg $name (stderr lacks 'pa_compiler: ' prefix)" >&2
      neg_fail=$((neg_fail + 1))
      neg_failed="$neg_failed $name"
      continue
    fi
    neg_pass=$((neg_pass + 1))
  done
fi

echo
echo "selfhost e2e: pass=$pass fail=$fail skip=$skip | neg pass=$neg_pass fail=$neg_fail"
if [ "$neg_fail" != "0" ]; then
  echo "failed negatives:$neg_failed" >&2
  exit 1
fi
if [ "$pass" != "0" ]; then
  echo "stage totals over $pass cases: parse=${tot_parse}us lower=${tot_lower}us emit=${tot_emit}us | cc=${tot_cc}ms run=${tot_run}ms"
fi
if [ "$fail" != "0" ]; then
  echo "failed cases:$failed_cases" >&2
  exit 1
fi
exit 0
