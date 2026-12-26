# unannotated def element type inference (local annotation + arithmetic -> generator[int]).


def gen(n: int):
    i: int = n * 2
    yield i
    yield i - 1


def main() -> int:
    s: int = 0
    for x in gen(3):
        s = s + x
    print(s)
    return 0


print(main())
