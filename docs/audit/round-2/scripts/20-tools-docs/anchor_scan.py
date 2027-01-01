#!/usr/bin/env python3
"""Conservative GitHub-flavored markdown anchor existence scan (read-only).

Checks relative local links of the form file.md#slug.  Slug rules approximate
GitHub: NFKC, lowercase, drop punctuation (except word chars/hyphen/space),
spaces -> hyphens, duplicate headings get -1/-2 suffixes.  Code fences and
inline code are blanked before heading extraction.  Reports only high-level
mismatches (target file exists but no computed slug).  It does NOT parse
URL-encoded punctuation exhaustively; treat output as triage.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s#]+)(?:#([^)\s]+))?\)")
HEAD_RE = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"```.*?```", re.S)
INLINE_RE = re.compile(r"`[^`\n]*`")


def blank_code(text: str) -> str:
    text = FENCE_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    return INLINE_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def slug(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw).strip().lower()
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE)
    return re.sub(r"\s+", "-", s)


def headings(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in text.splitlines():
        m = HEAD_RE.match(line)
        if not m:
            continue
        base = slug(m.group(1))
        n = counts.get(base, 0)
        counts[base] = n + 1
    # GitHub duplicate suffix mapping: first occurrence has no suffix.
    out: set[str] = set()
    seen: dict[str, int] = {}
    for line in text.splitlines():
        m = HEAD_RE.match(line)
        if not m:
            continue
        b = slug(m.group(1))
        idx = seen.get(b, 0)
        seen[b] = idx + 1
        out.add(b if idx == 0 else f"{b}-{idx}")
    return {s: 0 for s in out}


checked = missing = 0
for md in sorted((ROOT / "docs").rglob("*.md")):
    raw = md.read_text(encoding="utf-8", errors="replace")
    text = blank_code(raw)
    for lm in LINK_RE.finditer(text):
        target, frag = lm.group(1), lm.group(2)
        if not frag or target.startswith(("http://", "https://", "mailto:")):
            continue
        if "." not in target and "/" not in target:
            continue
        dest = (md.parent / target).resolve()
        if not dest.is_file():
            continue  # file-level checker covers missing files
        checked += 1
        try:
            heads = headings(dest.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        want = frag.replace("%20", "-")
        if want not in heads:
            ln = text[: lm.start()].count("\n") + 1
            print(f"{md.relative_to(ROOT)}:{ln}: missing #{frag} -> {target}")
            missing += 1
print(f"anchor links checked={checked}, approximate missing={missing}")
