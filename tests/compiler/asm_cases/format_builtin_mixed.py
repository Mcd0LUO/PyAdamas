def main() -> int:
    a: int = 42
    b: float = 1.5
    s: str = format(a, "05d")
    t: str = format(b, ".3f")
    print(s)
    print(t)
    print(len(s))
    return 0

main()
