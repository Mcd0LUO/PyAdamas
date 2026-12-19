BASE: int = 100


def bump(x: int) -> int:
    return x + BASE


def main() -> int:
    def twice(v: int) -> int:
        return bump(v) * 2

    return twice(3)


print(main())