import math


def main() -> None:
    print(math.comb(10, 3), math.comb(5, 8), math.perm(6, 3), math.perm(3, 5))
    xs: list[int] = [2, 3, 4, 5]
    ys: list[int] = [1, 2, 3, 4]
    print(math.prod(xs), math.sumprod(xs, ys))
    p1: list[float] = [0.0, 0.0]
    p2: list[float] = [3.0, 4.0]
    print(math.dist(p1, p2))
    fs: list[float] = [1e100, 1.0, -1e100]
    print(math.fsum(fs))
    fs2: list[float] = [0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]
    print(math.fsum(fs2))
    print(1.0 // 0.1, -7.0 // 2.0, -7.0 % 2.0)
    print(math.fabs(-3.5), math.copysign(2.0, -1.0), int((3.0).is_integer()), int((3.5).is_integer()))
    print(math.ulp(1.0) > 0.0)
    b = b"abc"
    print(b[0], b[-1])


main()
