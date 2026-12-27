# pathlib.Path.parents: parent sequence (list[pathlib.Path]) aligned with CPython semantics.
import sys
from pathlib import Path

p = Path("a/b/c")
ps = p.parents
print("len", len(ps))
print("items", str(ps[0]).replace("\\", "/"), str(ps[1]).replace("\\", "/"), str(ps[2]).replace("\\", "/"))
print("neg", str(ps[-1]).replace("\\", "/"))
print("parent_eq", str(p.parent).replace("\\", "/") == str(ps[0]).replace("\\", "/"))

out: list[str] = []
for q in p.parents:
    out.append(str(q).replace("\\", "/"))
print("iter", out)

trail = Path("a/b/")
print("trail", len(trail.parents), str(trail.parents[0]).replace("\\", "/"), str(trail.parents[1]).replace("\\", "/"))

single = Path("x")
print("single", len(single.parents), str(single.parents[0]).replace("\\", "/"))

dot = Path(".")
print("dot", len(dot.parents))

if sys.platform == "win32":
    root = Path("C:/")
else:
    root = Path("/")
print("root", len(root.parents))

deep = Path("a/b/c/d/e")
print("deep_len", len(deep.parents), str(deep.parents[0]).replace("\\", "/"), str(deep.parents[-1]).replace("\\", "/"))
# --- expect ---
# len 3
# items a/b a .
# neg .
# parent_eq True
# iter ['a/b', 'a', '.']
# trail 2 a .
# single 1 .
# dot 0
# root 0
# deep_len 5 a/b/c/d .
