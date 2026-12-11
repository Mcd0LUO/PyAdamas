def main() -> int:
    a: tuple[int] = (5,)
    b: tuple[int, int, int] = (1, 2, 3)
    c: tuple[int, int, int, int] = (4, 5, 6, 7)
    print(a[0])
    print(b[2])
    print(c[3])
    return 0

main()
