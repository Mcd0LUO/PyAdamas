# if-branch suspension point in generator body (yield inside branch).


def pick(n: int) -> Generator[int, None, None]:
    if n > 10:
        yield n
    else:
        yield n * 2
    yield 0


def main() -> int:
    for v in pick(3):
        print(v)
    for v in pick(20):
        print(v)
    return 0


print(main())
