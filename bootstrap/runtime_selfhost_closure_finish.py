def make_adder(k: int):
    def add(x: int) -> int:
        return x + k
    return add


def make_counter(start: int):
    def bump(step: int) -> int:
        nonlocal start
        start += step
        return start
    return bump


def main() -> None:
    add5 = make_adder(5)
    add7 = make_adder(7)
    print(add5(1), add5(10), add7(3))
    c = make_counter(10)
    print(c(1), c(2), c(5))
    prefix: str = "v="
    def fmt(x: int) -> str:
        return prefix + str(x)
    print(fmt(42))
    def outer(a: int) -> int:
        def inner(b: int) -> int:
            def leaf(d: int) -> int:
                return a + b + d
            return leaf(4)
        return inner(3)
    print(outer(1), outer(10))


main()
