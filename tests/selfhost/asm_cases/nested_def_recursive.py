def main() -> int:
    def fact(n: int) -> int:
        if n <= 1:
            return 1
        return n * fact(n - 1)

    total: int = 0
    i: int = 1
    while i <= 6:
        total += fact(i)
        i += 1
    return total


print(main())