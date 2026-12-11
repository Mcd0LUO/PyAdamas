def main() -> int:
    xs: list[int] = [1, 2, 3]
    last: int = xs.pop()
    first: int = xs.pop(0)
    xs.insert(1, 9)
    print(last)
    print(first)
    print(len(xs))
    i: int = 0
    while i < len(xs):
        print(xs[i])
        i += 1
    return 0

main()
