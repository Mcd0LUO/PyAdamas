def main() -> None:
    d: dict[int, int] = {}
    i: int = 0
    while i < 80:
        d[i] = i * 3
        i += 1
    print(len(d), d[0], d[79], d.get(99, -1))
    d.pop(10)
    d.pop(20)
    del d[30]
    print(len(d), 10 in d, 20 in d, 30 in d, d.pop(999, -7))
    c: dict[int, int] = d.copy()
    print(len(c), c == d, c.popitem()[0])
    ks: list[int] = list(d.keys())
    vs: list[int] = list(d.values())
    print(len(ks), len(vs), ks[0], vs[0])
    items: list[tuple[int, int]] = list(d.items())
    print(len(items), items[0][0], items[0][1])
    d2: dict[int, int] = {100: 1000, 1: 999}
    d.update(d2)
    print(len(d), d[1], d[100])
    # Sparse clear + tombstone-heavy sliding insert/delete.
    s: dict[int, int] = {1: 10, 2: 20}
    s.clear()
    print(len(s))
    j: int = 0
    while j < 40:
        s[j] = j
        if j >= 5:
            del s[j - 5]
        j += 1
    print(len(s), s[39])
    # BigInt keys exercise rt_dict_big_fits_i64 and rt_dict_big_hash.
    b: dict[object, int] = {}
    big1: object = 10 ** 30
    big2: object = 10 ** 30 + 1
    small_big: object = 42
    b[big1] = 1
    b[big2] = 2
    b[small_big] = 3
    print(len(b), b[10 ** 30], b[10 ** 30 + 1], b[42])
    # dict.from_pairs / set from list.
    xs: list[int] = [3, 1, 4, 1, 5, 9]
    st: set[int] = set(xs)
    print(len(st), 4 in st, 2 in st)
    st.pop()
    print(len(st))
    # defaultdict bump + get_opt.
    cnt: dict[str, int] = {}
    for w in ["a", "b", "a", "c", "a"]:
        cnt[w] = cnt.get(w, 0) + 1
    print(cnt["a"], cnt["b"], cnt["c"])


main()
