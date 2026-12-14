# R56 covmod canonical：str/bytes 增量赋值（+= / *= 非原地，走 Repeat/Concat）。
s: str = "ab"
s += "cd"
print(s)
s *= 2
print(s)
b: bytes = b"xy"
b += b"z"
print(b)
b *= 2
print(b)

# --- expect ---
# abcd
# abcdabcd
# b'xyz'
# b'xyzxyz'
