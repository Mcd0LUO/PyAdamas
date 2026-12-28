# CPython oracle for decimal/base formatting and integer rounding.
def text_int(x: int) -> str:
    return str(x)


def text_u64(x: u64) -> str:
    return str(x)


def base_texts(x: int) -> None:
    print(hex(x), oct(x), bin(x))


def base_u64(x: u64) -> None:
    print(hex(x), oct(x), bin(x))


def rounded(x: int, n: int) -> int:
    return round(x, n)


def build_text(n: int) -> str:
    out = ""
    i = 0
    while i < n:
        out = out + str(i) + ","
        i += 1
    return out


print(text_int(0), text_int(9), text_int(10), text_int(999), text_int(1000))
print(text_int(-1), text_int(-999), text_int(-1000), text_int(1234567890123456789))
print(text_int(-(1 << 63)), text_int((1 << 63) - 1))
print(-(1 << 63), (1 << 63) - 1)
base_texts(0)
base_texts(1)
base_texts(255)
base_texts(-255)
base_texts(-(1 << 63))
base_texts((1 << 63) - 1)
u: u64 = 18446744073709551615
print(u)
print(text_u64(0), text_u64(9), text_u64(999), text_u64(1000), text_u64(u))
base_u64(0)
base_u64(10)
base_u64(u)
print(rounded(15, -1), rounded(25, -1), rounded(35, -1), rounded(-15, -1), rounded(-25, -1))
print(rounded(149, -2), rounded(150, -2), rounded(250, -2), rounded(251, -2))
print(rounded(123456789, -3), rounded(123456500, -3), rounded(123456, -6), rounded(500000, -6))
print(rounded(500001, -6), rounded(1, 5), rounded(-1, 5), rounded(123, 0))
print(rounded(12345, -19), rounded(-12345, -19))
print(build_text(12))
