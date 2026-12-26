# explicit return (no value) in generator body terminates the suspend state machine.


def gen(n: int):
    yield n
    if n > 0:
        return
    yield n + 1


def main() -> int:
    s: int = 0
    for x in gen(5):
        s = s + x
    for y in gen(0):
        s = s + y
    print(s)
    return 0


print(main())
