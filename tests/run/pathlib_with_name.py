# pathlib.Path.with_name(): replaces the last filename segment, invalid names raise ValueError.
from pathlib import Path
print(Path("/a/b/c.txt").with_name("d.txt"))
print(Path("x.txt").with_name("y.txt"))
print(Path("/a/b/").with_name("c"))
print(Path("/a/b/c.txt").with_name("d.txt").name)
for bad in ["", "a/b"]:
    try:
        Path("/a/b").with_name(bad)
        print("no error", repr(bad))
    except ValueError:
        print("ValueError", repr(bad))
try:
    Path("").with_name("x")
    print("no error empty")
except ValueError:
    print("ValueError empty")

# --- expect ---
# /a/b/d.txt
# y.txt
# /a/c
# d.txt
# ValueError ''
# ValueError 'a/b'
# ValueError empty
