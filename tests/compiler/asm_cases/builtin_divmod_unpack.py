# divmod (int and big paths) + tuple unpacking assignment.
def main() -> int:
    a: int = 17
    b: int = 5
    q, r = divmod(a, b)
    print(q, r)
    print(divmod(7, 3))
    print(divmod(-7, 3))
    x: big = 1180591620717411303424
    y: big = 9223372036854775808
    p, m = divmod(x, 7)
    print(p, m)
    divmod(x, y)
    print(divmod(x, y))
    return 0

main()
