def main() -> int:
    total: int = 0
    i: int = 0
    while i < 3:
        def scaled(x: int) -> int:
            return x * (i + 1)

        total += scaled(10)
        i += 1
    return total
print(main())
