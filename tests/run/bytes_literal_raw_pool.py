def show(b: bytes) -> str:
    return str(len(b)) + ":" + b.hex()

a: bytes = b"\xff"
b: bytes = b"\xc3"
c: bytes = b"\x00\xff\x80\xc3\xa9"
d: bytes = b"\xe4\xb8\xad"
e: bytes = b"a\"b\c\nd\te"
s: str = "é中🙂" + b.decode("latin-1")

print(show(a), show(b), show(c), show(d), show(e))
print(len(s), len(s.encode()))
print(a[0], b[0], c[2], d[0])
print((c + a).hex(), show(c[1:4]), list(d))
print(bytes([255, 0, 128]).hex())
print("ascii" * 3, "ü" * 2)

# --- expect ---
# 1:ff 1:c3 5:00ff80c3a9 3:e4b8ad 9:6122625c630a640965
# 4 11
# 255 195 128 228
# 00ff80c3a9ff 3:ff80c3 [228, 184, 173]
# ff0080
# asciiasciiascii üü
