# generator with non-Generator annotation (-> int): element type inferred from yield.


def gen(n: int) -> int:
    yield n
    yield n + 1


def main() -> int:
    s: int = 0
    for x in gen(3):
        s = s + x
    print(s)
    return 0


print(main())
