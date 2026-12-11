def main() -> int:
    t: tuple[int, int] = (1, 2)
    s: int = 0
    for v in t:
        s += v
    print(s)
    return 0

main()
