#!/usr/bin/env python3
"""P0 回归套件（表驱动）：用例与期望在 tests/table/manifest.json，执行见 tools/table_suite.py。

用法保持兼容：`python tests/test_p0_regressions.py <compiler> [RuntimeRegression.test_name ...]`。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
from table_suite import DEFAULT_MANIFEST, load_manifest, main as table_main  # noqa: E402


def main() -> int:
    args = list(sys.argv[1:])
    cmd = ["--manifest", str(DEFAULT_MANIFEST), "--suite", "p0"]
    if args and not args[0].startswith("-"):
        cmd.extend(["--compiler", str(Path(args.pop(0)).resolve())])
    selectors = [a for a in args if not a.startswith("-")]
    if selectors:
        manifest = load_manifest(DEFAULT_MANIFEST)
        ids = []
        for sel in selectors:
            if sel.startswith("RuntimeRegression."):
                method = sel.split(".", 1)[1]
                ids.extend(sorted(cid for cid in manifest["cases"]
                                  if cid.startswith("p0/" + method + "/")))
            else:
                ids.append(sel)
        for cid in dict.fromkeys(ids):
            cmd.extend(["--case", cid])
    return table_main(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
