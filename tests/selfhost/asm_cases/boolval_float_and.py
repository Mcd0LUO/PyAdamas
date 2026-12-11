def main() -> int:
    a: float = 1.5
    b: float = 0.0
    print(a and b)
    print(a and 2.5)
    t: float = 0.0 and 3.5
    print(t)
    return 0

main()
