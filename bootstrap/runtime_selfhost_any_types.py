def main() -> None:
    xs: list[object] = [None, True, False, 42, 3.5, "hi", [1, 2]]
    for x in xs:
        print(type(x).__name__, int(isinstance(x, int)), int(isinstance(x, str)))


main()
