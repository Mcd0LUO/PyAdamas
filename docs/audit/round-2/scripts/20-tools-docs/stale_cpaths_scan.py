#!/usr/bin/env python3
"""Count doc mentions of old runtime C paths with exact extension matching.

Unlike a naive \\.c token match, this does not treat ``rt_abi.cpya`` as a
missing ``rt_abi.c``.  Scans docs/**/*.md except docs/audit (historical
audit snapshots).  A mention is "missing" when the resolved file does not
exist; plain-text prose paths are included (Markdown link checker does not
cover them).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
DOCS = ROOT / "docs"
# .c/.h only, with a negative lookahead so a .cpya module is not truncated.
TOKEN = re.compile(r"(?:\.\./)*runtime/[A-Za-z0-9_./-]+\.(?:c|h)(?!pya|[A-Za-z0-9_])")

files = 0
occ = 0
for md in sorted(DOCS.rglob("*.md")):
    if "audit" in md.relative_to(DOCS).parts:
        continue
    text = md.read_text(encoding="utf-8", errors="replace")
    missing = []
    for m in TOKEN.finditer(text):
        rel = m.group(0)
        # Bare "runtime/..." prose paths are repo-root relative; relative
        # links ("../../runtime/...") resolve from the markdown directory.
        if rel.startswith("runtime/"):
            p = (ROOT / rel).resolve()
        else:
            p = (md.parent / rel).resolve()
        if not p.exists():
            line = text[: m.start()].count("\n") + 1
            missing.append((line, rel))
    if missing:
        files += 1
        occ += len(missing)
        print(f"{md.relative_to(ROOT)}: {len(missing)}")
        for line, rel in missing:
            print(f"  :{line} {rel}")
print(f"files={files} missing_occurrences={occ}")
