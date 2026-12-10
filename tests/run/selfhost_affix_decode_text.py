# R19 自举缺口：str.startswith/endswith(tuple)、str.decode、from __future__ import、
# 模块级容器默认值，以及 Path.read_text 的完整文本模式（UTF-8 校验 / 通用换行 /
# errors= 运行期策略）。输出与 CPython 3.14 逐字节一致。
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# 1) startswith/endswith 的元组形态（CPython str/bytes 都接受 tuple）。
PREFIXES = ("http://", "https://", "mailto:", "#")
cases = ["http://a", "https://b", "mailto:c", "#d", "ftp://e", "", "httpx"]
for s in cases:
    print(s.startswith(PREFIXES), s.endswith(("a", "b", "d", "x")))
print("empty tuple:", "abc".startswith(()), "abc".endswith(()))
print("empty str:", "abc".startswith(("",)), "abc".endswith(("",)))
print("unicode:", "中文abc".startswith(("中文",)), "中文abc".endswith(("bc",)))
b = b"abcdef"
print("bytes:", b.startswith((b"ab", b"zz")), b.endswith((b"ef", b"zz")), b.startswith(()))

# 2) str.decode：CPython 里 subprocess 的 stdout 是 bytes；本实现用 str 承载时
#    .decode() 与 bytes.decode 同语义（对真 str 幂等）。
x = "hello".encode().decode()
print(x, len(x))
y = "中文".encode().decode()
print(y, len(y), y[0], y[1])

# 3) 非字面量默认值：默认表达式是模块级容器（此前 codegen 报 E3001）。
EXPECTED = ["alpha", "beta", "gamma"]


def check(actual: list[str], expected: list[str] = EXPECTED) -> bool:
    return actual == expected


print("default global:", check(["alpha", "beta", "gamma"]), check(["alpha"]))

# 4) read_text 完整文本模式。
d = tempfile.mkdtemp()
p = Path(d) / "t.txt"
p.write_bytes(b"line1\r\nline2\rline3\nend")  # CRLF / 单独 CR / LF
print(repr(p.read_text()))
print(len(p.read_text()))
p.write_bytes("第一行\nsecond\n".encode("utf-8"))
print(len(p.read_text()))
p.write_bytes(b"abc\xffdef")
try:
    p.read_text()
    print("no raise")
except UnicodeDecodeError:
    print("UnicodeDecodeError")
print(repr(p.read_text(errors="replace")))
print(repr(p.read_text(errors="ignore")))
p.write_bytes(b"x" * 6000 + b"\xff" + b"\r\nend\r")  # 跨 iconv 块 + 尾部单独 CR
print(len(p.read_text(errors="replace")))
p.unlink()
os.rmdir(d)

# --- expect ---
# True True
# True True
# True False
# True True
# False False
# False False
# False True
# empty tuple: False False
# empty str: True True
# unicode: True True
# bytes: True True False
# hello 5
# 中文 2 中 文
# default global: True False
# 'line1\nline2\nline3\nend'
# 21
# 11
# UnicodeDecodeError
# 'abc�def'
# 'abcdef'
# 6006
