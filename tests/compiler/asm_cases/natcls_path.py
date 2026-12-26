# pathlib.Path construction/fields/methods (/ operator, joinpath, with_suffix).
from pathlib import Path

p = Path("/tmp/pa_natcls_only/py57.txt")
print(p.name, p.stem, p.suffix)
print(str(p.parent))
q = p / "child"
print(str(q))
print(str(p.joinpath("a", "b")))
print(str(p.with_suffix(".md")))
print(str(p.with_name("x.log")))
print(p.is_absolute(), Path("rel.txt").is_absolute())
print(len(p.parts) > 0)
print(p.exists())
