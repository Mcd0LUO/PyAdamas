# Selfhost gaps: str.startswith/endswith(tuple), str.decode, from __future__ import,
# module-level container defaults, and full text mode of Path.read_text (UTF-8 validation / universal newlines /
# errors= runtime policy). Output matches CPython 3.14 byte-for-byte.
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# 1) Tuple form of startswith/endswith (CPython str/bytes accept tuple).
PREFIXES = ("http://", "https://", "mailto:", "#")
cases = ["http://a", "https://b", "mailto:c", "#d", "ftp://e", "", "httpx"]
for s in cases:
    print(s.startswith(PREFIXES), s.endswith(("a", "b", "d", "x")))
print("empty tuple:", "abc".startswith(()), "abc".endswith(()))
print("empty str:", "abc".startswith(("",)), "abc".endswith(("",)))
print("unicode:", "中文abc".startswith(("中文",)), "中文abc".endswith(("bc",)))
b = b"abcdef"
print("bytes:", b.startswith((b"ab", b"zz")), b.endswith((b"ef", b"zz")), b.startswith(()))

# 2) str.decode: in CPython subprocess stdout is bytes; this implementation carries it as str, where
#    .decode() has the same semantics as bytes.decode (idempotent on real str).
x = "hello".encode().decode()
print(x, len(x))
y = "中文".encode().decode()
print(y, len(y), y[0], y[1])

# 3) Non-literal defaults: default expression is a module-level container (codegen previously reported E3001).
EXPECTED = ["alpha", "beta", "gamma"]


def check(actual: list[str], expected: list[str] = EXPECTED) -> bool:
    return actual == expected


print("default global:", check(["alpha", "beta", "gamma"]), check(["alpha"]))

# 4) Full text mode of read_text.
d = tempfile.mkdtemp()
p = Path(d) / "t.txt"
p.write_bytes(b"line1\r\nline2\rline3\nend")  # CRLF / lone CR / LF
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
p.write_bytes(b"x" * 6000 + b"\xff" + b"\r\nend\r")  # spans iconv block + trailing lone CR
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
