def main() -> None:
    print(repr((1,)), repr((1, 2)), repr(("a", "b")))
    s: set[int] = set()
    print(s)
    d: dict[str, int] = {"a": 1}
    print(d)
    xs: list[object] = [None, True, 42, 3.5, "hi", [1, 2]]
    print(xs)
    for x in xs:
        print(str(x), repr(x))


main()
