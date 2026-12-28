# CPython oracle for ordinary string/byte sequences and long-pattern overlap.
def split_text(s: str, sep: str, limit: int) -> list[str]:
    return s.split(sep, limit)


def split_binary(s: bytes, sep: bytes, limit: int) -> list[bytes]:
    return s.split(sep, limit)


def text(s: str, sep: str) -> None:
    print(s.find(sep), s.rfind(sep), s.count(sep))
    for limit in [-9, -1, 0, 1, 2, 17, 1000000]:
        parts = split_text(s, sep, limit)
        print(len(parts), sep.join(parts) == s, "界:".join(parts).encode().hex(), s.replace(sep, "界:", limit).encode().hex())


def binary(s: bytes, sep: bytes) -> None:
    print(s.find(sep), s.rfind(sep), s.count(sep))
    for limit in [-9, -1, 0, 1, 2, 17, 1000000]:
        parts = split_binary(s, sep, limit)
        print(len(parts), sep.join(parts) == s, b"\xff:".join(parts).hex(), s.replace(sep, b"\xff:", limit).hex())


for s in ["", "a", ":a::b:", "aaa" * 50, "ab" * 100, "界\x00🙂" * 32, "ab" * 128 + "xyz", "x:" * 80]:
    for sep in [":", "a", "aaa", "\x00", "界", "a" * 32, "a" * 33, "ab" * 17, "ab" * 16 + "ax", "界\x00🙂" * 6]:
        text(s, sep)
        binary(s.encode(), sep.encode())

for v in ["", " ", "\v\t\n", "  abc 界\n def\t", "x\r\n" * 40]:
    print("|".join(v.split()).encode().hex(), b"|".join(v.encode().split()).hex())

binary(b"\xff\x00\xff" * 55, b"\xff\x00\xff" * 11)
for n in [33, 255, 256, 257, 4096, 65536, 65537]:
    pat = "a" * (n - 1) + "b"
    data = "a" * (n + 16) + "b"
    print(data.find(pat), data.rfind(pat), data.count(pat), len(data.split(pat)), data.replace(pat, "!")[0:20])
    repeated = "a" * (n + 1)
    print(repeated.find(pat), repeated.rfind(pat), repeated.count(pat))

try:
    split_text("hello", "", 1)
except ValueError:
    print("empty text separator")
try:
    split_binary(b"hello", b"", 1)
except ValueError:
    print("empty bytes separator")
