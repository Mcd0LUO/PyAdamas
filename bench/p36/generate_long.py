#!/usr/bin/env python3
"""Generate isolated P36 long-N source copies.

The original realistic and classic benchmark files are never modified.
Generated files live under bench/p36/generated and can be deleted/regenerated.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P36 = ROOT / "bench" / "p36"
MANIFEST = P36 / "p36_manifest.json"

N_RE = re.compile(
    r"(?m)^(\s*(?:static\s+)?(?:constexpr\s+)?(?:const\s+)?(?:(?:int|i32|i64|usize)\s+)?N"
    r"(?:\s*:\s*[^=\n]+)?\s*=\s*)\d+"
)
DEFINE_N_RE = re.compile(r"(?m)^(\s*#define\s+N\s+)\d+")

P36_EXTS = {
    "py": ".py",
    "go": ".go",
    "cpp": ".cpp",
    "c": ".c",
    "rust": ".rs",
}

CLASSIC_DIRS = {
    "py": ROOT / "bench" / "compare",
    "go": ROOT / "bench" / "compare",
    "cpp": ROOT / "bench" / "compare",
    "c": ROOT / "bench" / "compare" / "ports",
    "rust": ROOT / "bench" / "compare" / "ports",
}


def replace_n(text: str, value: int, source: Path) -> str:
    new, count = N_RE.subn(lambda m: m.group(1) + str(value), text, count=1)
    if count != 1:
        new, count = DEFINE_N_RE.subn(
            lambda m: m.group(1) + str(value), text, count=1)
    if count != 1:
        raise ValueError("could not find a unique N assignment in %s" % source)
    return new


def write_copy(source: Path, target: Path, n: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    # 统一文件尾为单个换行，避免源文件末尾多余空行被原样带入生成副本。
    text = replace_n(source.read_text(encoding="utf-8"), n, source).rstrip("\n") + "\n"
    target.write_text(text, encoding="utf-8", newline="\n")


def generate_p36_long(manifest: dict, only=None) -> list[Path]:
    out = P36 / "generated" / "long"
    written = []
    tasks = manifest["tasks"]
    if only:
        tasks = {k: v for k, v in tasks.items() if k in set(only)}

    for task in tasks:
        n = int(manifest["long_n"][task])
        for lang, ext in P36_EXTS.items():
            src = P36 / "cases" / (task + ext)
            if not src.is_file():
                continue
            dst = out / lang / (task + ext)
            write_copy(src, dst, n)
            written.append(dst)
    return written


def generate_classic_long(manifest: dict, only=None) -> list[Path]:
    out = P36 / "generated" / "classic_long"
    spec = manifest["classic_long"]["complexity_and_provisional_n"]
    names = list(spec) if not only else [x for x in only if x in spec]
    written = []

    for name in names:
        n = int(spec[name]["long_n"])
        for lang, ext in P36_EXTS.items():
            src = CLASSIC_DIRS[lang] / (name + ext)
            if not src.is_file():
                continue
            dst = out / lang / (name + ext)
            write_copy(src, dst, n)
            written.append(dst)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--p36", action="store_true", help="generate six P36 long cases")
    ap.add_argument("--classic", action="store_true", help="generate 12 classic long cases")
    ap.add_argument("--all", action="store_true", help="generate both suites")
    ap.add_argument("--tasks", nargs="*", help="filter task/case names")
    args = ap.parse_args(argv)

    if not (args.p36 or args.classic or args.all):
        ap.error("choose --p36, --classic, or --all")

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    written = []
    if args.p36 or args.all:
        written += generate_p36_long(manifest, args.tasks)
    if args.classic or args.all:
        written += generate_classic_long(manifest, args.tasks)

    for path in written:
        print(path.relative_to(ROOT))
    print("generated %d files" % len(written))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
