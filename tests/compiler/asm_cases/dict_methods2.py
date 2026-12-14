# R60 cov-set canonical：dict 方法余项（copy/update/pop/popitem/keys/views/
# fromkeys/dict(d)/dict(**kwargs)/dict(pairs)/{**a} 解包）。
d: dict[str, int] = {"a": 1, "b": 2}
e = d.copy()
e["c"] = 3
d.update({"d": 4})
d.update(f=5, g=6)
d.update({"h": 7}, i=8)
print(sorted(d.items()), sorted(e.items()))
ks = d.keys()
vs = d.values()
print(len(ks), len(vs), "a" in ks)
p = d.pop("a")
print(p, "a" in d)
d.pop("zz", -1)
i = d.popitem()
print(isinstance(i, tuple), len(d))
f = dict.fromkeys(["x", "y"], 0)
print(sorted(f.items()))
print(len(dict.fromkeys(range(3))))
c = dict(d)
print(c["b"])
k = dict(x=1, y=2)
print(sorted(k.items()))
pr = dict([("m", 1), ("n", 2)])
print(sorted(pr.items()))
a = {"x": 1}
b = {"y": 2}
m = {**a, **b}
print(sorted(m.items()))
d.clear()
print(len(d))

# --- expect ---
# [('a', 1), ('b', 2), ('d', 4), ('f', 5), ('g', 6), ('h', 7), ('i', 8)] [('a', 1), ('b', 2), ('c', 3)]
# 7 7 True
# 1 False
# True 5
# [('x', 0), ('y', 0)]
# 3
# 2
# [('x', 1), ('y', 2)]
# [('m', 1), ('n', 2)]
# [('x', 1), ('y', 2)]
# 0
