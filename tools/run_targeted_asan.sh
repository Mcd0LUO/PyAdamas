#!/usr/bin/env bash
# Targeted Linux ASan regression runner for core runtime/RC/GC/container paths.
# Builds pyadamas_rt_asan on demand and compares each case against "# --- expect ---".
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_DIR="${PYADAMAS_BUILD_DIR:-$ROOT/build/native}"
JOBS="${BUILD_JOBS:-4}"

while [ $# -gt 0 ]; do
  case "$1" in
    --build-dir)
      BUILD_DIR="$2"
      shift 2
      ;;
    --jobs)
      JOBS="$2"
      shift 2
      ;;
    *)
      echo "usage: $0 [--build-dir DIR] [--jobs N]" >&2
      exit 2
      ;;
  esac
done

PYA="$BUILD_DIR/pyadamas"
if [ ! -x "$PYA" ]; then
  echo "run_targeted_asan: missing compiler executable: $PYA" >&2
  exit 2
fi

cmake --build "$BUILD_DIR" --target pyadamas_rt_asan -j "$JOBS"

TMP="$(mktemp -d -t pa-targeted-asan-XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

O0_CASES=(
  refcount_string_field.py
  gc_cycle_collector.py
  rc_ownership_transfer.py
  dict_set_literals.py
  gc_generational_cycles.py
  exception_dunder_values.py
  gc_scan_narrow_bitmap.py
  dict_set_delete_methods.py
  gc_construct_pin_roots.py
  slice_assign_ops.py
  exception_flow_basics.py
  rc_container_ops.py
  str_leaf_gc_accounting.py
  gc_incremental_cycle_churn.py
  stdlib_struct_pack.py
  class_chained_getitem_float.py
  class_slice_setitem.py
  closure_cycle_gc_skips_finalizer.py
  neg_quiet_nan_list.py
  optional_int_none_zero.py
)

O2_CASES=(
  closure_cycle_gc_skips_finalizer.py
  optional_int_none_zero.py
)

run_case() {
  local opt="$1"
  local name="$2"
  local src="$ROOT/tests/run/$name"
  local bin="$TMP/${name%.py}_O${opt}"
  local out="$TMP/${name%.py}_O${opt}.out"
  local exp="$TMP/${name%.py}_O${opt}.exp"
  "$PYA" build --asan "-O${opt}" -o "$bin" "$src" >/dev/null
  ASAN_OPTIONS=detect_leaks=0 "$bin" >"$out"
  python3 - "$src" "$exp" <<'PY'
import pathlib, sys
src, exp = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
lines = src.read_text(encoding="utf-8").splitlines()
out = []
in_exp = False
for line in lines:
    if line.strip() == "# --- expect ---":
        in_exp = True
        continue
    if in_exp:
        if line.startswith("# "):
            out.append(line[2:])
        elif line == "#":
            out.append("")
        else:
            break
exp.write_text("\n".join(out) + "\n", encoding="utf-8")
PY
  if ! diff -u "$exp" "$out"; then
    echo "run_targeted_asan: FAIL $name (-O${opt})" >&2
    exit 1
  fi
  echo "run_targeted_asan: OK $name (-O${opt})"
}

for c in "${O0_CASES[@]}"; do
  run_case 0 "$c"
done
for c in "${O2_CASES[@]}"; do
  run_case 2 "$c"
done
echo "run_targeted_asan: ALL OK (${#O0_CASES[@]} O0 + ${#O2_CASES[@]} O2)"
