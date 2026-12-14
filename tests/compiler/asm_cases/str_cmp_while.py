def main() -> int:
    i: int = 0
    s: str = "a"
    n: int = 0
    while s != "aaaa" and i < 5:
        s += "a"
        n += 1
        i += 1
    print(s)
    print(n)
    return 0

main()
