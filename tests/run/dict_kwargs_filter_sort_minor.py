# P3 minor items + list[list] natural ordering (N6/N7/N9 and family)
#
# Earlier behavior:
#   * N6  dict(x=1, y=2) had static type dict[unknown, unknown] -> printed as
#         "<dict object>", and index read went through the unknown path.
#   * N7  filter(None, heterogeneous list) kept empty strings (unknown truthiness treated as nonzero),
#         and element printing lacked repr quotes.
#   * N9  sum(list[float]) used naive accumulation (CPython 3.12+ uses Neumaier compensated sum).
#   * list[list] natural ordering was a no-op (kind-3 machine word, comparing heap addresses).
# This test compares with CPython; all opt levels agree.

# -- 1) dict(**kwargs) static type (N6) ---------------------------------
print(dict(x=1, y=2))
print(dict(a="x", b="y"))
d: dict[str, int] = dict(p=5, q=7)
print(d, d["p"] + d["q"], len(d))
print(dict())
e = dict(k="v")
print(e["k"] + "!")
print(sorted(dict(a=1, b=2).keys()))

# -- 2) filter(None, heterogeneous) / unknown truthiness (N7) -----------
xs: list[object] = [0, 1, "", "a", 2]
print(list(filter(None, xs)))
ys: list[str] = ["", "a", "", "b"]
print(list(filter(None, ys)))
zs: list[object] = [0, 0.0, "x", 1]
print(list(filter(None, zs)))
# bool() on unknown uses Python truthiness too
for v in xs:
    print(bool(v))
n: object = ""
print(bool(n), bool("a"), bool(0), bool(2))

# -- 3) sum(list[float]) uses CPython Neumaier compensated sum (N9) -----
print(sum([0.1] * 10))
print(sum([1e16, 1.0, -1e16]))
print(sum([0.1, 0.2, 0.3], 0.0))
print(sum([1e300, 1e300, -1e300]))
print(sum([2.0**53, 1.0, 1.0]))
fs: list[float] = []
for i in range(1000):
    fs.append(1.0 / (i + 1))
print(sum(fs))
print(sum([1, 2, 3]), sum([1.5, 2.5]), sum([]), sum([0.5]))

# -- 4) list[list] natural ordering (kind-4 descriptor) -----------------
rows: list[list[int]] = [[2, 9], [1, 5], [2, 3], [1, 5]]
rows.sort()
print(rows)
w: list[list[str]] = [["b", "x"], ["a", "z"], ["a", "y"]]
print(sorted(w))
m: list[list[float]] = [[1.5, 2.0], [1.5, 1.0], [0.5, 9.0]]
print(sorted(m))
# Two levels of nesting
deep: list[list[list[int]]] = [[[2, 1]], [[1, 2]], [[1, 1]]]
print(sorted(deep))
# Empty inner list: shorter prefix sorts first
sp: list[list[int]] = [[1, 2], [1], [], [1, 2, 3]]
sp.sort()
print(sp)
# --- expect ---
# {'x': 1, 'y': 2}
# {'a': 'x', 'b': 'y'}
# {'p': 5, 'q': 7} 12 2
# {}
# v!
# ['a', 'b']
# [1, 'a', 2]
# ['a', 'b']
# ['x', 1]
# False
# True
# False
# True
# True
# False True False True
# 1.0
# 1.0
# 0.6
# 1e+300
# 9007199254740994.0
# 7.485470860550345
# 6 4.0 0 0.5
# [[1, 5], [1, 5], [2, 3], [2, 9]]
# [['a', 'y'], ['a', 'z'], ['b', 'x']]
# [[0.5, 9.0], [1.5, 1.0], [1.5, 2.0]]
# [[[1, 1]], [[1, 2]], [[2, 1]]]
# [[], [1], [1, 2], [1, 2, 3]]
