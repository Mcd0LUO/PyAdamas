# pathlib.Path.rglob: recursive glob (equivalent to glob("**" + "/" + pattern)), reusing the same
# glob engine's ** branch. Compared byte-for-byte with CPython.
import tempfile
from pathlib import Path

d = Path(tempfile.mkdtemp())
(d / "a").mkdir()
(d / "a" / "b").mkdir()
(d / "x.py").write_text("x")
(d / "a" / "y.py").write_text("y")
(d / "a" / "b" / "z.py").write_text("z")
(d / "a" / "data.txt").write_text("t")

print(sorted(p.name for p in d.rglob("*.py")))
print(sorted(p.name for p in d.rglob("*.txt")))
print(sorted(str(p.relative_to(d)).replace("\\", "/") for p in d.rglob("a/*.py")))
print(len(list(d.rglob("nothing*"))))
print(len(list(d.glob("*.py"))))
print(sorted(p.name for p in d.rglob("*")))

# --- expect ---
# ['x.py', 'y.py', 'z.py']
# ['data.txt']
# ['a/y.py']
# 0
# 1
# ['a', 'b', 'data.txt', 'x.py', 'y.py', 'z.py']
