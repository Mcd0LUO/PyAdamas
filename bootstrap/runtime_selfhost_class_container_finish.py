def main() -> None:
    l: object = [1, 2, 3]
    print(len(l), l[0], l[-1], 2 in l, 9 in l)
    l[1] = 20
    print(l[0], l[1], l[2])
    d: object = {"a": 1, "b": 2}
    print(len(d), d["a"], "a" in d, "z" in d)
    d["c"] = 3
    print(len(d), d["c"])
    s: object = "h\u00e9llo"
    print(len(s), s[1], "\u00e9" in s, "x" in s)
    r: object = range(2, 9, 2)
    print(len(r), 4 in r, 5 in r)
    total: int = 0
    for x in l:
        total += x
    print("sum", total)
    do: object = {"k": 1}
    print(list("ab"), list(do), list(range(3)))
    fl: list[float] = [1.5, 2.5]
    fo: object = fl
    print(fo[0], fo[1])
    bad: object = 5
    try:
        print(len(bad))
    except TypeError as e:
        print("len_err", str(e))
    try:
        print(1 in bad)
    except TypeError:
        print("in_err")


main()
