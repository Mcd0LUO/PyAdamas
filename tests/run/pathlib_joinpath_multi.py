# pathlib.Path.joinpath(*parts)（0.952）：变长参数，链式拼接。
from pathlib import Path
print(Path("/a").joinpath("b"))
print(Path("/a").joinpath("b", "c"))
print(Path("/a").joinpath("b", "c", "d"))
print(Path("/a").joinpath())
print(Path("x").joinpath("y.txt").name)

# --- expect ---
# /a/b
# /a/b/c
# /a/b/c/d
# /a
# y.txt
