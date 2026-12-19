# B13 canonical：zip 值形态（2 参、str 实参物化、strict=False 关键字求值）。
def main() -> int:
    xs: list[int] = [1, 2, 3]
    ys: list[str] = ["a", "b", "c"]
    z = zip(xs, ys)
    w = zip(xs, "pq", strict=False)
    v = zip(ys, xs)
    print(1, 2)
    return 0

main()
