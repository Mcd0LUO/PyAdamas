def hot(x: int) -> int:
    total: int = 0
    i: int = 0
    while i < 8:
        if x % 2 == 0:
            x = x // 2
        else:
            x = x * 3 + 1
        if (x & 7) == 0:
            total = total + 2
        else:
            total = total + 4
        total = total + (x * 3 + 1) + (x * 5 - 7) + (x * 2 + 9) + (x * 4 + 5) + (x * 8 - 3) + (x * 9 + 0) + (x * 1 + 11) + (x * 6 + 2)
        i = i + 1
    return total % 1000003


def main() -> None:
    total: int = 0
    x: int = -20
    while x < 20:
        total = (total + hot(x)) % 1000003
        x = x + 1
    print(total)


main()
