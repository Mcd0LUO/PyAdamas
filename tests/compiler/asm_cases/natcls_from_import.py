# from-import native classes (date/Path/re compile construction and global types).
from datetime import date
from pathlib import Path
from re import compile

d = date(2024, 3, 15)
print(d.isoformat(), d.weekday())
p = Path("/tmp/x.txt")
print(p.name, p.suffix)
r = compile("ab+")
m = r.search("xabb")
if m is not None:
    print(m.group(0))
