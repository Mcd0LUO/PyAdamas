# Path.parent / relative_to edge cases: root/sole segment and equal paths return
# non-empty normalized Path values (CPython "..." semantics).
from pathlib import Path

for s in ["a", "a/b", ".", "/", "/a", "a/"]:
    print(str(Path(s).parent).replace("\\", "/"))
print(str(Path("a/b").relative_to("a")))
print(str(Path("a").relative_to("a")))
print(str(Path("/a").relative_to("/")))
print(str(Path("/").relative_to("/")))
print(str(Path("a/b/c").relative_to("a/b")))
print(str(Path("a/b").relative_to("a/b")))

# --- expect ---
# .
# a
# .
# /
# /
# .
# b
# .
# a
# .
# c
# .
