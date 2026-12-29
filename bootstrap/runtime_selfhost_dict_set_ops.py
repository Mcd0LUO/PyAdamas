def main() -> None:
    a: set[int] = {1, 2, 3}
    b: set[int] = {2, 3, 4}
    print(sorted(list(a | b)))
    print(sorted(list(a & b)))
    print(sorted(list(a - b)))
    print(sorted(list(a ^ b)))
    c: set[int] = {1, 2, 3}
    c &= b
    print(sorted(list(c)))
    d: set[int] = {1, 2, 3}
    d -= b
    print(sorted(list(d)))
    e: set[int] = {1, 2, 3}
    e ^= b
    print(sorted(list(e)))


main()
