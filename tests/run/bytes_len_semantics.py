# pub invariant for bytes values (pub == len == byte count):
# non-ASCII bytes from os.read / read_bytes / bytes.fromhex / int.to_bytes (same family fix).
# Baseline bug: these entries used str_new counting UTF-8 code points, so 0xc3 0xa9 two bytes counted as 1 code point,
# making len() too small and indexing/slicing inconsistent with len.
import os
import tempfile
from pathlib import Path

d = tempfile.mkdtemp()
p = Path(d) / "bin.dat"
p.write_bytes(bytes([0xc3, 0xa9, 0x0a]))

rb = p.read_bytes()
print(len(rb), rb[0], rb[1], rb[2])

fd = os.open(str(p), os.O_RDONLY)
data = os.read(fd, 16)
print(len(data), data[0], data[1], data[2])
os.close(fd)

h = bytes.fromhex("c3a9")
print(len(h), h[0], h[1])
print(h == bytes([0xc3, 0xa9]))

# int.to_bytes static type is still unknown: pin byte count only (baseline 1, CPython 2).
print(len((50089).to_bytes(2, "big")))

b = bytes([0xc3, 0xa9])
print(len(b), b[0], b[1])
print(len(b.upper()), len(b.lower()), len(b.capitalize()))
print(b.hex())

e = "é".encode()
print(len(e), e[0], e[1])
print(len(e.decode()), e.decode() == "é")
print(len(b.decode()), b.decode())

p.unlink()
os.rmdir(d)

# --- expect ---
# 3 195 169 10
# 3 195 169 10
# 2 195 169
# True
# 2
# 2 195 169
# 2 2 2
# c3a9
# 2 195 169
# 1 True
# 1 é
