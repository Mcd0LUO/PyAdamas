def main() -> int:
    xs: list[int] = [1, 2]
    ys: list[int] = [3, 4, 5]
    def f() -> int:
        return xs[1] + ys[0]
    return f()
print(main())
