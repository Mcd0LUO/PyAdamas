# A1 silent-wrong-value regression: class instance subscript returns float, used directly (print/str/unknown arg/container)
# previously print(b[1]) printed the double's integer bit pattern.
class Box:
    data: list[float]
    def __init__(self, d: list[float]) -> None:
        self.data = d
    def __getitem__(self, i: int) -> float:
        return self.data[i]


b: Box = Box([1.5, 2.5, 3.5])
print(b[1])
v: float = b[1]
print(v)
print(str(b[1]))
print(repr(b[1]))
xs: list[float] = [b[0], b[2]]
print(xs)
total: float = 0.0
total = total + b[2]
print(total)

# --- expect ---
# 2.5
# 2.5
# 2.5
# 2.5
# [1.5, 3.5]
# 3.5
