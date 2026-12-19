# pathlib.Path.rglob：递归 glob（等价 glob("**" + "/" + pattern)），复用同一个
# glob 引擎的 ** 分枝。与 CPython 逐字节对拍。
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
