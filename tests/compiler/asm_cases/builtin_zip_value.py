# zip value form (2 args, str arg materialization, strict=False keyword evaluation).
def main() -> int:
    xs: list[int] = [1, 2, 3]
    ys: list[str] = ["a", "b", "c"]
    z = zip(xs, ys)
    w = zip(xs, "pq", strict=False)
    v = zip(ys, xs)
    print(1, 2)
    return 0

main()
