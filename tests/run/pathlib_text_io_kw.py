# pathlib.Path.read_text/write_text 的 encoding=/errors= 关键字（R16 签名表）。
# 运行期按 UTF-8 读写；encoding="utf-8" 与 CPython 逐字节等价。
# 同时钉住 os.getenv 的 Optional[str] 返回窄化。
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
