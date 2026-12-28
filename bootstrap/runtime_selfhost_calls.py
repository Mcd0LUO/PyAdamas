# Imported as source by the pilot; the native factorial wraps at 64 bits.
import math


def show_math(x: float, n: int) -> None:
    print(math.isnan(x), math.isinf(x), math.isfinite(x))
    print(math.degrees(x), math.radians(x))
    print(math.factorial(n), math.isqrt(n))


def errors(n: int) -> None:
    try:
        print(math.factorial(n))
    except ValueError as err:
        print(str(err))
    try:
        print(math.isqrt(n))
    except ValueError as err:
        print(str(err))


def check_math() -> None:
    show_math(0.0, 0)
    show_math(-1.25, 20)
    show_math(180.0, 65)
    show_math(math.inf, 66)
    show_math(math.nan, 9223372036854775807)
    errors(-1)
    errors(-9223372036854775807 - 1)
    show_math(1.0, 9)


def show_hash(text: str) -> None:
    print(hash(text), hash(text))


def check_hash() -> None:
    show_hash("")
    show_hash("abc")
    show_hash("a\x00b")
    show_hash("中文🙂")
    print(hash(42), hash(-17))


def text_pair(a: str, b: str) -> None:
    print(a == b, a < b, a.startswith(b), a.endswith(b))
    print(a.find(b), a.rfind(b), a.count(b), a.find(b, -4, -1))
    print(a.isascii(), a.isdigit(), a.isalpha(), a.isalnum(), a.isspace(), a.islower(), a.isupper())
    print(repr(a + b), repr(a[::-1]), repr(a[1::2]), repr(a[1:]))


def byte_pair(data: bytes, sub: bytes) -> None:
    print(data[::-1].hex(), data[1::2].hex(), data[1:3].hex())
    joined = data
    joined += sub
    print(joined.hex())
    print(data.find(sub), data.rfind(sub), data.count(sub), data.startswith(sub), data.endswith(sub))
    print(data.find(sub, -4, -1), data.count(sub, 2, 6), data.isascii())


def codepoint(n: int) -> None:
    print(ord(chr(n)))


def check_text() -> None:
    text_pair("", "")
    text_pair("Abc", "c")
    text_pair("ab123", "ab")
    text_pair("01234567", "01234567")
    text_pair("é", "世界")
    text_pair("中文🙂", "🙂")
    text_pair("a\x00b", "a")
    text_pair("longer than eight", "eight")
    text_pair("界a🙂中ß\x00β9Z你好", "🙂")
    text_pair("abcdefghijklmno" + "pqrstuvwxyz", "!")
    byte_pair(b"", b"")
    byte_pair(b"aaaaaa", b"aa")
    byte_pair(b"a\x00b\xffa\x00", b"a\x00")
    byte_pair(b"ab", b"abc")
    byte_pair(b"\x00\xff\x80bytes0123456789\x00", b"\xfe")
    codepoint(0)
    codepoint(127)
    codepoint(128)
    codepoint(2047)
    codepoint(2048)
    codepoint(65535)
    codepoint(65536)
    codepoint(1114111)
    try:
        print(ord("ab"))
    except TypeError as err:
        print(str(err))


def case_text(s: str, chars: str) -> None:
    print(repr(s.upper()), repr(s.lower()), repr(s.capitalize()), repr(s.title()), repr(s.swapcase()))
    print(repr(s.strip()), repr(s.lstrip()), repr(s.rstrip()))
    print(repr(s.strip(chars)), repr(s.lstrip(chars)), repr(s.rstrip(chars)))


def case_bytes(s: bytes, chars: bytes) -> None:
    print(s.upper().hex(), s.lower().hex(), s.capitalize().hex(), s.title().hex(), s.swapcase().hex())
    print(s.strip().hex(), s.lstrip().hex(), s.rstrip().hex())
    print(s.strip(chars).hex(), s.lstrip(chars).hex(), s.rstrip(chars).hex())


def check_transforms() -> None:
    case_text("", "")
    case_text(" aBc-D9f\t", "")
    case_text("\r\n\t  ", " \t")
    case_text("xx界aBcß🙂YZxx", "x")
    case_text("界界a\x00B界", "界")
    case_text(" A\x00b  ", " \x00")
    case_bytes(b"", b"")
    case_bytes(b" aBc-D9f\t", b"")
    case_bytes(b"\r\n\t  ", b"\t ")
    case_bytes(b"\x00aBc\x00", b"\x00")
    case_bytes(b"\x80ABC\x80", b"\x80")


def check_containers() -> None:
    ints = [4, -1, 7, 4, 0]
    print(4 in ints, 9 in ints, ints.count(4), ints.count(9))
    print(ints.index(4), ints.index(4, 1), ints.index(4, -4, 5))
    one = [9]
    print(list(reversed(ints)), list(reversed(one)))
    floats = [0.0, 1.5, -2.0]
    print(1.5 in floats, -0.0 in floats, 3.0 in floats)
    start = 0
    stop = 10
    step = 2
    r = range(start, stop, step)
    print(4 in r, 5 in r, sum(r), sum(r, 3), any(r), all(r))
    print(any(range(start, 3)), all(range(1, stop)))


def check_reductions() -> None:
    ints = [5, -3, 12, 0, 7, 7, -1, 4, 9, 2]
    print(sum(ints), sum(ints, 100), min(ints), max(ints))
    ints.reverse()
    print(ints)
    floats = [1e16, 1.0, -1e16, 1.0, 0.5, 0.5, -0.25, 0.25, 2.0, -2.0]
    print(sum(floats, 0.0), sum(floats, 1.5))
    r = range(1, 100, 2)
    print(sum(r), sum(r, 0.5), sum(range(0, 0), 0.0), sum(range(5, 0, -2), 1.0))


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


def check_formatting() -> None:
    print(text_int(0), text_int(999), text_int(1000), text_int(-1234567890123456789))
    print(text_int(-9223372036854775807 - 1), text_int(9223372036854775807))
    base_texts(255)
    base_texts(-255)
    u: u64 = 18446744073709551615
    print(u, text_u64(u), text_u64(999), text_u64(1000))
    base_u64(u)
    print(rounded(15, -1), rounded(25, -1), rounded(-15, -1), rounded(150, -2))
    print(build_text(12))
