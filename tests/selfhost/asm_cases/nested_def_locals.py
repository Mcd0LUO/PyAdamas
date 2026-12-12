def main() -> int:
    def sum_sq(n: int) -> int:
        acc: int = 0
        i: int = 1
        while i <= n:
            if i % 2 == 0:
                acc += i * i
            else:
                acc += i
            i += 1
        return acc

    return sum_sq(5) + sum_sq(3)


print(main())