# int.from_bytes / float.fromhex / bytes.fromhex: previously raised an explicit "unbound method" error.
print(int.from_bytes(b"\x00\x01", "big"), int.from_bytes(b"\x01\x00", "little"))
print(int.from_bytes(b"\x00\x00\x00\x02", "big"))
print(int.from_bytes(b"\x01", "big"))
print(float.fromhex("0x1.8p+1"))
print(float.fromhex("0x1.0000000000000p+0"))
print(bytes.fromhex("41 42") == b"AB")
print(bytes.fromhex("4142") == b"AB")
print(len(bytes.fromhex("")))

# --- expect ---
# 1 1
# 2
# 1
# 3.0
# 1.0
# True
# True
# 0
