# multiple generator functions (gen table indices g0/g1 and double function slot occupancy).


def evens(n: int) -> Generator[int, None, None]:
    i: int = 0
    yield i
    yield i + 2


def odds(n: int) -> Generator[int, None, None]:
    yield n
    yield n + 1


def main() -> int:
    s: int = 0
    for x in evens(2):
        s = s + x
    for y in odds(7):
        s = s + y
    print(s)
    return 0


print(main())
