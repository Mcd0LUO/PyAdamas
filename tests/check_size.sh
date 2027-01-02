#!/usr/bin/env bash
# Native tree: the historical C++ translation-unit and include checks live at cpp-final.
set -euo pipefail
cd "$(dirname "$0")/.."
# Windows' WindowsApps/python3 may be a store placeholder stub returning 49, so probe by running it.
PY_BIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys' >/dev/null 2>&1; then
    PY_BIN="$cand"
    break
  fi
done
if [ -z "$PY_BIN" ]; then
  echo "compiler layout: no working python3 or python found" >&2
  exit 1
fi
"$PY_BIN" - "$@" <<'PY'
from collections import Counter
from pathlib import Path
import sys
sys.path.insert(0, "tools")
import selfhost_manifest as manifest
paths = [Path(f).relative_to(Path.cwd()) for group in manifest.GROUPS
         for f in manifest.group_paths(group)]
paths.append(Path(manifest.source_path("frontend.py")).relative_to(Path.cwd()))
counts = Counter(paths)
actual = set(Path("src").rglob("*.py"))
if set(counts) != actual or max(counts.values()) != 1:
    raise SystemExit(f"manifest mismatch: extra={actual-set(paths)}, missing={set(paths)-actual}, duplicates={[p for p,n in counts.items() if n>1]}")
for path in sorted(actual):
    lines = len(path.read_bytes().splitlines())
    if lines > 1200:
        raise SystemExit(f"{path}: {lines} > 1200")
print(f"compiler layout: {len(actual)} declared sources, all <= 1200 lines")
legacy = sorted(str(p) for p in Path("tests").rglob("f[0-9]*.py"))
if legacy:
    raise SystemExit("test names must not use f<number> prefixes: " + ", ".join(legacy[:5]))

# The Linux runtime list is also consumed by the standalone TSan builder.
prefix = "set(PYADAMAS_RT_PARTS "
manifest_line, = (line for line in Path("CMakeLists.txt").read_text(encoding="utf-8").splitlines()
                  if line.startswith(prefix) and line.endswith(")"))
units = Counter("rt_" + name + ".c" for name in manifest_line[len(prefix):-1].split())
runtime = Path("runtime")
sources = {p.name for p in runtime.glob("*.c")} - {"rt_win32_init.c", "rt_win_abi.c"}
duplicates = [name for name, count in units.items() if count != 1]
if set(units) != sources or duplicates:
    raise SystemExit(f"runtime layout: missing={sorted(sources-set(units))}, "
                     f"extra={sorted(set(units)-sources)}, duplicates={duplicates}")
sizes = {p: len(p.read_bytes().splitlines()) for p in runtime.rglob("*")
         if p.suffix in (".c", ".h")}
large = [p for p in sizes if sizes[p] > 1200]
print(f"runtime layout: {len(units)} Linux units, {len(sizes)} C/header files, "
      f"{sum(sizes.values())} lines, {len(large)} above 1200 (advisory)")
if "--runtime-sizes" in sys.argv:
    for file in sorted(sizes, key=lambda p: (-sizes[p], p)):
        print(f"{sizes[file]:5} {file}")
PY
"$PY_BIN" -Wignore tools/selfhost_split_check.py --quiet
