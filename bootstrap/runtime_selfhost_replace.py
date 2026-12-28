# This fixture runs unchanged under CPython and both native runtimes.
def text(s: str, old: str, new: str) -> None:
    for limit in [-7, -1, 0, 1, 2, 5, 1000000]:
        result = s.replace(old, new, limit)
        print(len(result), result.encode().hex())


def binary(s: bytes, old: bytes, new: bytes) -> None:
    for limit in [-7, -1, 0, 1, 2, 5, 1000000]:
        result = s.replace(old, new, limit)
        print(len(result), result.hex())


for s in ["", "a", "aaa", "abababa", "a\x00ß界🙂a", "界界界", "a" * 100]:
    for old in ["", "a", "aa", "aba", "界", "🙂", "\x00", "a" * 32, "a" * 33]:
        for new in ["", "xy", "🙂\x00"]:
            text(s, old, new)
            binary(s.encode(), old.encode(), new.encode())

binary(b"\xff\x00\xff", b"\xff", b"\x80\x00")
binary(b"\x00\x80\xff", b"", b"\xff")
text("界a界", "界", "界")
text("ab" * 200, "ab", "🙂")


def search(s: str, sub: str) -> None:
    for start in [-50, -3, 0, 1, 4, 8, 1000]:
        for end in [-30, -1, 0, 2, 6, 1000]:
            print(s.find(sub, start, end), s.rfind(sub, start, end), s.count(sub, start, end))


for sub in ["", "界", "界🙂", "🙂", "a", "\x00", "aa", "界" * 10, "界" * 11]:
    search("a界🙂界🙂a\x00aa界", sub)
    search("界" * 25, sub)
