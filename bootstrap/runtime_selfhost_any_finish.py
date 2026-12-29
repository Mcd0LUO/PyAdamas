vals: list[object] = [1, 1.5, "s", True, None, -0.0, 3.25]
for v in vals:
    print(v, isinstance(v, float), isinstance(v, int), isinstance(v, str))
a: object = 2.5
b: object = 2
print(a + b, a * b, a == 2.5, b == 2, a < b, b < a)
d: object = {"x": "a", "y": "b"}
print(d["y"], "x" in d, "y" in d, 1.5 in vals, 2.5 in vals)
fl: list[float] = [1.5, 2.5]
fo: object = fl
print(fo[0], fo[1], fo[0] + fo[1])
print(float("3.5") + 1.0, abs(-1.5), 2.0 ** 3)
