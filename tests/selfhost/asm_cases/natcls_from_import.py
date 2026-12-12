# R57 T-COV B04：from-import 原生类（date/Path/Pattern 的 compile）构造与全局类型。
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
