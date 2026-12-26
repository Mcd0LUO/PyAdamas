# heap-element generator (yield str -> rc_inc on suspended value; for-gen elements as str).


def words() -> Generator[str, None, None]:
    yield "a"
    yield "b" + "c"


def main() -> int:
    total: int = 0
    for w in words():
        total = total + len(w)
    print(total)
    return 0


print(main())
