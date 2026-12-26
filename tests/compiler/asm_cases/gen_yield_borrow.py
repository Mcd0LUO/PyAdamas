# generator object bound then iterated (borrowed sequence reference semantics during loop).


def gen(n: int) -> Generator[int, None, None]:
    yield n
    yield n + 1


def main() -> int:
    g = gen(10)
    s: int = 0
    for x in g:
        s = s + x
    print(s)
    return 0


print(main())
