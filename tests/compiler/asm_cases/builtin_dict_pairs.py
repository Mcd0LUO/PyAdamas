# R60 B13 canonical：dict((k, v) 对可迭代) 构造（pa_dict_from_pairs；
# list-of-pairs / tuple-of-pairs / dict(zip(...)) 三种实参形态）。
def f(keys: list[str], vals: list[int]) -> None:
    d1 = dict([("a", 1), ("b", 2)])
    d2 = dict((("x", 3), ("y", 4)))
    d3 = dict(zip(keys, vals))
    print(d1)
    print(d2)
    print(d3)
    print(len(d1), d1["a"], d2["y"], d3["q"])

f(["p", "q"], [7, 8])
