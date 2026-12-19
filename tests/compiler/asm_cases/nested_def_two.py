def main() -> int:
    def add(a: int, b: int) -> int:
        return a + b

    def sub(a: int, b: int) -> int:
        return a - b

    return add(7, 2) * sub(7, 2)


print(main())