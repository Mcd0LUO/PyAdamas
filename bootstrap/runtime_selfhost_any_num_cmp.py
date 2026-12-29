def cmp_pair(a: object, b: object) -> None:
    print(a == b, a != b, a < b, a <= b, a > b, a >= b)


def main() -> None:
    # Exact int64 vs binary64 boundaries (INT64_MAX rounds up to 2^63).
    imax: int = 9223372036854775807
    imin: int = -9223372036854775807 - 1
    big_pos: float = 9223372036854775808.0
    big_neg: float = -9223372036854775808.0
    nan: float = float("nan")
    inf: float = float("inf")
    cmp_pair(imax, big_pos)
    cmp_pair(imax, float(imax))
    cmp_pair(imin, big_neg)
    cmp_pair(imin + 1, big_neg)
    cmp_pair(0, -0.0)
    cmp_pair(0, 0.25)
    cmp_pair(0, -0.25)
    cmp_pair(5, 5.5)
    cmp_pair(-5, -5.5)
    cmp_pair(1, nan)
    cmp_pair(1, inf)
    cmp_pair(1, -inf)
    # Dynamic arithmetic, division, floor division, modulo, negation, inversion.
    xs: list[object] = [7, 2.5, -3, "ab"]
    a: object = xs[0]
    b: object = xs[1]
    c: object = xs[2]
    print(a + c, a - c, a * c, a // c, a % c, a / c)
    print(a + b, b - a, a * b, b // a, b % a)
    print(-a, -b, ~7)
    s: object = xs[3]
    print(s + "cd", s * 3)
    # BigInt mixed with int/float through dynamic domain.
    big: object = 10 ** 25
    print(big == 10 ** 25, big > 5, big < 5.0)
    print((big + 1) - big)
    # Dynamic int/float dict probing exercises pa_num_probe_key and pa_num_cmp_words.
    di: dict[int, str] = {1: "one", 2: "two", 0: "zero"}
    df: dict[float, str] = {1.0: "fone", 2.5: "ftwo"}
    one_f: object = 1.0
    one_i: object = 1
    half: object = 1.5
    print(one_f in di, half in di, one_i in df, 2.5 in df)


main()
