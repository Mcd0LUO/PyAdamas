# pathlib.Path.read_text/write_text encoding=/errors= keywords (signature table).
# Runtime reads/writes UTF-8; encoding="utf-8" equivalent to CPython byte-for-byte.
# Also pins Optional[str] return narrowing for os.getenv.
import os
import tempfile
from pathlib import Path

d = tempfile.mkdtemp()
p = Path(d) / "note.txt"
p.write_text("第一行\nsecond\n", encoding="utf-8")
print(p.read_text(encoding="utf-8"))
print(p.read_text(encoding="utf-8", errors="replace").splitlines())
print(p.read_text().splitlines())
p.write_text("alpha\nbeta\n", encoding="utf-8", errors="strict")
print(len(p.read_text(encoding="utf8")))
print(p.read_text())
print(p.exists(), p.name)
p.unlink()
os.rmdir(d)

v = os.getenv("PYADAMAS_R16_SURELY_UNSET_VAR")
if v is None:
    print("env none")
else:
    print(v)

# --- expect ---
# 第一行
# second
# 
# ['第一行', 'second']
# ['第一行', 'second']
# 11
# alpha
# beta
# 
# True note.txt
# env none
