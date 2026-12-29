def main() -> None:
    xs: list[int] = []
    i: int = 0
    while i < 20:
        xs.append(7)
        i += 1
    print(len(xs), xs[0], xs[-1])
    xs[2] = 99
    xs[-2] = 88
    print(xs[2], xs[18])
    try:
        print(xs[99])
    except IndexError:
        print("oob-get")
    try:
        xs[-99] = 1
    except IndexError:
        print("oob-set")
    # Copy range + slice reuse.
    src: list[int] = [10, 20, 30, 40, 50, 60]
    dst: list[int] = []
    k: int = 1
    while k < 5:
        dst.append(src[k])
        k += 1
    print(dst)
    dst = src[2:5]
    print(dst)
    # Mixed kind 0 -> 2 transition (pa_list_store_kind / pa_list_prep).
    mix: list[object] = [1, "two", 3, 4.5]
    mix[0] = "one"
    print(mix[0], mix[1], mix[2], mix[3])
    # Bulk heap fill (hits pa_list_fill heap==1 path + bitmap).
    hs: list[str] = []
    j: int = 0
    while j < 70:
        hs.append("ok")
        j += 1
    print(len(hs), hs[0], hs[69])
    # Truncation via slice del (pa_list_set_len).
    del xs[5:]
    print(len(xs), xs)
    # Mixed tuple dynamic get.
    t: tuple[int, float, bool] = (5, 2.5, True)
    ot: object = t
    print(t[0], t[1], t[2], ot == t)


main()
