def main() -> int:
    flags: list[bool] = [True, False, True]
    n: int = 0
    for f in flags:
        if f:
            n += 1
    print(n)
    return 0

main()
