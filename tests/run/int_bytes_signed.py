# int.from_bytes / int.to_bytes: signed keyword, byteorder keywords, length default,
# and overflow validation instead of silent truncation.
print(int.from_bytes(b"\xff", "big", signed=True))
print(int.from_bytes(b"\xff", "big"))
print(int.from_bytes(b"\x80", "little", signed=True))
print(int.from_bytes(b"\x00\xff", "big", signed=True))
print(int.from_bytes(b"\x00\xff", "little", signed=True))
print(int.from_bytes(b"\xff\xff", "big", signed=True))
print(int.from_bytes(b"\x00\x01", byteorder="little"))
print(int.from_bytes(b"\xfe", byteorder="big", signed=True))
print(int.from_bytes(b"\x00\x00\x00\x00\x00\x00\x00\x01"))
flag: bool = True
print(int.from_bytes(b"\x80", "big", signed=flag))
print((5).to_bytes(1, "big", signed=True))
print((-1).to_bytes(2, "big", signed=True))
print((-2).to_bytes(2, "little", signed=True))
print((255).to_bytes(2, byteorder="little"))
print((5).to_bytes())
print((5).to_bytes(length=2))
print((7).to_bytes(4, "little", signed=True))
print((5).to_bytes(1, "big", signed=flag))


def overflow_case(v: int, n: int, little: int, signed: int) -> None:
    try:
        if little == 1:
            if signed == 1:
                v.to_bytes(n, "little", signed=True)
            else:
                v.to_bytes(n, "little")
        else:
            if signed == 1:
                v.to_bytes(n, "big", signed=True)
            else:
                v.to_bytes(n, "big")
    except OverflowError as e:
        print("OverflowError", str(e))


overflow_case(-1, 1, 0, 0)
overflow_case(256, 1, 0, 0)
overflow_case(-129, 1, 0, 1)
overflow_case(128, 1, 0, 1)

# --- expect ---
# -1
# 255
# -128
# 255
# -256
# -1
# 256
# -2
# 1
# -128
# b'\x05'
# b'\xff\xff'
# b'\xfe\xff'
# b'\xff\x00'
# b'\x05'
# b'\x00\x05'
# b'\x07\x00\x00\x00'
# b'\x05'
# OverflowError can't convert negative int to unsigned
# OverflowError int too big to convert
# OverflowError int too big to convert
# OverflowError int too big to convert
