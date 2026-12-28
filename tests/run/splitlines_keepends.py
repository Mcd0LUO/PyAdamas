# A keepends expression is evaluated once, after the receiver.
def receiver() -> str:
    print("receiver")
    return "a\nb\r\n"


def option(n: int) -> int:
    print("option", n)
    return n


print(receiver().splitlines(keepends=option(2)))
print(receiver().splitlines(option(0)))


def flag(k: object) -> None:
    s = "a\r\n"
    print(s.splitlines(k), b"b\r".splitlines(keepends=k))


flag(True)
flag(False)
flag(-1)
flag(None)
flag(0.5)
flag("")
flag("yes")
print("a\r".splitlines(""), b"b\n".splitlines(b""))
print("a\r".splitlines(None), b"b\n".splitlines(0.5))
print("a\r".splitlines([]), b"b\n".splitlines([1]))


def test(v: bytes) -> None:
    print(bool(v), not v, len(v), "a\n".splitlines(v))
    if v:
        print("nonempty")
    else:
        print("empty")


test(b"")
test(b"x")
print(bool(b""), bool(b"a"))


def show(k: int) -> bool:
    print(k)
    return k > 0


try:
    "test".splitlines(show(1), keepends=show(2))
except TypeError as e:
    print(str(e))
try:
    b"test".splitlines(bad=show(3))
except TypeError as e:
    print(str(e))
try:
    "test".splitlines(show(4), show(5))
except TypeError as e:
    print(str(e))
try:
    b"z".splitlines(bad=show(6), other=show(7))
except TypeError as e:
    print(str(e))


source = ["ab\rcd" * 10]


class Keep:
    def __bool__(self) -> bool:
        source.clear()
        print("keep")
        return True


rows = source[0].splitlines(keepends=Keep())
print(len(rows), rows[0] == "ab\r", rows[-1], len(source))

# --- expect ---
# receiver
# option 2
# ['a\n', 'b\r\n']
# receiver
# option 0
# ['a', 'b']
# ['a\r\n'] [b'b\r']
# ['a'] [b'b']
# ['a\r\n'] [b'b\r']
# ['a'] [b'b']
# ['a\r\n'] [b'b\r']
# ['a'] [b'b']
# ['a\r\n'] [b'b\r']
# ['a'] [b'b']
# ['a'] [b'b\n']
# ['a'] [b'b\n']
# False True 0 ['a']
# empty
# True False 1 ['a\n']
# nonempty
# False True
# 1
# 2
# splitlines() takes at most 1 argument (2 given)
# 3
# splitlines() got an unexpected keyword argument 'bad'
# 4
# 5
# splitlines() takes at most 1 argument (2 given)
# 6
# 7
# splitlines() takes at most 1 keyword argument (2 given)
# keep
# 11 True cd 0
