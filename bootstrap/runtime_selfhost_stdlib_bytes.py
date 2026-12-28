# CPython oracle for P2-01 stdlib byte repetition, base64, hex decoding, and int/bytes.
import base64


def repeat_text(s: str, n: int) -> str:
    return s * n


def repeat_raw(b: bytes, n: int) -> bytes:
    return b * n


print(repeat_text("", 0), repeat_text("", 10), repeat_text("a", 0), repeat_text("a", -3))
print(repeat_text("ab", 3), repeat_text("ab", 4), repeat_text("abc", 5), repeat_text("hello!", 3))
print(len(repeat_text("xy", 20)), repeat_text("xy", 20))
print(repeat_text("\u00e9", 10), len(repeat_text("\u00e9", 10)))
print(repeat_raw(b"", 5), repeat_raw(b"ab", 0), repeat_raw(b"ab", -2))
print(repeat_raw(b"ab", 5).hex(), repeat_raw(b"\x00\xff\x80", 4).hex(), len(repeat_raw(b"\x01\x02", 9)))

samples = [
    b"",
    b"f",
    b"fo",
    b"foo",
    b"foob",
    b"fooba",
    b"foobar",
    b"1234567",
    b"12345678",
    b"123456789",
    b"1234567890",
    b"\x00\x01\x02\xfd\xfe\xff\x80\x7f\x3e\x3f",
    b"The quick brown fox jumps over the lazy dog.",
]
for raw in samples:
    enc = base64.b64encode(raw)
    uenc = base64.urlsafe_b64encode(raw)
    print(enc.decode("ascii"), uenc.decode("ascii"))
    print(base64.b64decode(enc).hex(), base64.b64decode(uenc).hex())

print(base64.b64decode(b"Zm 9v\nYm\tFy\r\n").hex())
print(base64.b64decode(b"MTIzNDU2Nzg=").hex())
print(base64.b64decode(b"Zm9vYmFy").hex())
print(base64.b64decode(b"++++////----____").hex())

bad_b64 = [b"A", b"ABBBB", b"Zm9vYmFyX"]
for raw in bad_b64:
    try:
        print(base64.b64decode(raw).hex())
    except ValueError as e:
        print("b64err", len(str(e)) > 0)

hex_inputs = [
    "",
    "00",
    "0fF0",
    "  01 02\t03\n04\r05 06 07 08  ",
    "deadBEEF0123456789abcdef",
    "00 11 22 33 44 55 66 77 88 99 aa bb cc dd ee ff",
]
for text in hex_inputs:
    out = bytes.fromhex(text)
    print(len(out), out.hex())

bad_hex = ["0", "012345678", "01234567zz", "ab cd ef gh"]
for text in bad_hex:
    try:
        print(bytes.fromhex(text).hex())
    except ValueError as e:
        print("hexerr", len(str(e)) > 0)

def show_int_bytes(val: int, size: int) -> None:
    be: bytes = val.to_bytes(size, "big")
    le: bytes = val.to_bytes(size, "little")
    print(be.hex(), le.hex(), int.from_bytes(be, "big"), int.from_bytes(le, "little"))


int_cases: list[tuple[int, int]] = [
    (0, 0),
    (0, 1),
    (0, 8),
    (1, 1),
    (255, 2),
    (256, 2),
    (0x01020304, 4),
    (0x0102030405060708, 8),
    (0x7FFFFFFFFFFFFFFF, 8),
]
for pair in int_cases:
    show_int_bytes(pair[0], pair[1])

print(int.from_bytes(b"", "big"), int.from_bytes(b"", "little"))
print(int.from_bytes(b"\x01\x02\x03\x04\x05\x06\x07", "big"))
print(int.from_bytes(b"\x01\x02\x03\x04\x05\x06\x07", "little"))
