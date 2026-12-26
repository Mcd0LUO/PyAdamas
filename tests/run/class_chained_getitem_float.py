# Chained subscripts on mixed returns from __getitem__ and custom __float__ scalar conversion (compiler-issues #12, #18).
import math


class Scalar:
    v: float

    def __init__(self, v: float) -> None:
        self.v = v

    def __float__(self) -> float:
        return self.v


class Box:
    data: list[int]

    def __init__(self, data: list[int]) -> None:
        self.data = data

    def __getitem__(self, k):
        if isinstance(k, slice):
            return Box(self.data[k.start:k.stop])
        return self.data[k]


class FloatBox:
    data: list[float]

    def __init__(self, data: list[float]) -> None:
        self.data = data

    def __getitem__(self, k):
        if isinstance(k, slice):
            return FloatBox(self.data[k.start:k.stop])
        return Scalar(self.data[k])


b = Box([10, 20, 30, 40])
s = b[1:3]
print(s[0], b[1:3][1])
fb = FloatBox([1.5, 2.75])
x = fb[0]
print(float(x), math.floor(float(x)))

# --- expect ---
# 20 30
# 1.5 1
