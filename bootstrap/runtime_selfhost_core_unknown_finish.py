vals: list[object] = [1, 2.5, "x", True, None, 0, False, ""]
for v in vals:
    print(v, v is None, bool(v))
d: dict[object, object] = {}
d[1] = "a"
d["k"] = 2.5
d[2.5] = None
print(d[1], d["k"], d[2.5])
l = [10, 20, 30]
print(10 in l, 15 in l, len(l))
s = {1, 2, 3}
print(2 in s, 4 in s, len(s))
x = 10 ** 9
print(x, x + 1, x // 3)
