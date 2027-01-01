# Read-only AST syntax check for the 21 audited shards (no import/bytecode write).
import ast
from pathlib import Path

root = Path(r"D:\code\py\PyAdamas\src")
files = sorted((root / "typecheck").glob("*.py")) + sorted((root / "ir").glob("*.py"))
bad = 0
for p in files:
    try:
        ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        print("OK  ", p.relative_to(root))
    except SyntaxError as e:
        bad += 1
        print("FAIL", p, e.lineno, e.msg)
print("files:", len(files), "syntax errors:", bad)
raise SystemExit(1 if bad else 0)
