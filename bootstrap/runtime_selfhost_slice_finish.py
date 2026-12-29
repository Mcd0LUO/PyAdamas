def main() -> None:
    a: list[int] = [1, 2, 3, 4, 5]
    a[1:3] = [20, 30, 40]
    print(a)
    a[::2] = [100, 200, 300]
    print(a)
    del a[1::2]
    print(a)
    print(list("abé"))
    r1 = range(1, 5)
    r2 = range(10, 0, -3)
    print(len(r1), len(r2), repr(r1), repr(r2))


main()
