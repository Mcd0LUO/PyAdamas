#!/usr/bin/env python3
'''Check that relative Markdown links under docs/ point to existing files.

Only file existence is checked, not anchors; http(s)/mailto and pure-anchor links are
skipped, and brackets inside code fences or inline code are ignored (constructs like
`[0](a)` or `list[int](pyobj)` in code or pseudocode would otherwise false-positive).
Paths resolve relative to the md file's directory, and repo-root-relative paths are
accepted. docs/archive/ is frozen and skipped.
'''
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, 'docs')
LINK = re.compile(r'\[[^\]]*\]\(([^)\s]+)\)')
FENCE = re.compile(r'```.*?```', re.S)
INLINE = re.compile(r'`[^`\n]*`')

def strip_code(text: str) -> str:
    # Replace with equal-length spaces to preserve line numbers.
    def blank(m):
        return re.sub(r'[^\n]', ' ', m.group(0))
    text = FENCE.sub(blank, text)
    return INLINE.sub(blank, text)

def main() -> int:
    bad = []
    total = 0
    for dirpath, dirnames, files in os.walk(DOCS):
        # docs/archive/ is frozen; do not fix stale links there.
        if os.path.basename(dirpath) == 'archive':
            dirnames[:] = []
            continue
        for fn in sorted(files):
            if not fn.endswith('.md'):
                continue
            full = os.path.join(dirpath, fn)
            with open(full, encoding='utf-8') as f:
                raw = f.read()
            text = strip_code(raw)
            for m in LINK.finditer(text):
                target = m.group(1)
                if target.startswith(('http://', 'https://', 'mailto:', '#')):
                    continue
                target = target.split('#', 1)[0]
                if not target:
                    continue
                # Bare words without extensions or path separators are usually inline prose/pseudocode, not links.
                if '.' not in target and '/' not in target:
                    continue
                total += 1
                rel_to_md = os.path.normpath(os.path.join(dirpath, target))
                rel_to_root = os.path.normpath(os.path.join(ROOT, target))
                if os.path.exists(rel_to_md) or os.path.exists(rel_to_root):
                    continue
                line = text[:m.start()].count(chr(10)) + 1
                bad.append((os.path.relpath(full, ROOT), line, target))
    for path, line, target in bad:
        print(f'{path}:{line}: 链接指向不存在的文件: {target}')
    print(f'检查 {total} 个相对链接，{len(bad)} 个失效')
    return 1 if bad else 0

if __name__ == '__main__':
    sys.exit(main())