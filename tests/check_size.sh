#!/usr/bin/env bash
# Native tree: the historical C++ translation-unit and include checks live at cpp-final.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 - <<'PY'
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
PY
python3 -Wignore tools/selfhost_split_check.py --quiet
