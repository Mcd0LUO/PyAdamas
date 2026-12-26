# dict[str, float] lookup mixed with int arithmetic/comparison.
d: dict[str, float] = {"a": 2.0}
x: int = 3
print(d["a"] * 2.0 + 1.0, d["a"] > x)
