# Implicit numeric promotion of container elements: list / dict int -> float (assignment and args).

from functools import reduce


def total(xs: list[float]) -> float:
    s = 0.0
    for x in xs:
        s = s + x
    return s


def getf(d: dict[str, float]) -> float:
    return d["a"]


def addf(a: float, b: float) -> float:
    return a + b


def stotal(xs: set[float]) -> float:
    s = 0.0
    for x in xs:
        s = s + x
    return s


ys: list[float] = [1, 2, 3]
print(total([1, 2]))
print(total(ys))
print(getf({"a": 1}) + 0.5)
print(reduce(addf, [1, 2, 3], 0.5))
print(stotal({1, 2, 3}))

# --- expect ---
# 3.0
# 6.0
# 1.5
# 6.5
# 6.0
