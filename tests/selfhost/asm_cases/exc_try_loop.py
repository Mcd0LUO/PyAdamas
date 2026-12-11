def main() -> int:
    i: int = 0
    total: int = 0
    while i < 4:
        try:
            if i == 2:
                raise ValueError("two")
            total += i
        except ValueError:
            total += 10
        i += 1
    print(total)
    return 0

main()
