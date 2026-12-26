# Bound method stored in a **local variable** and then called (pure compile-time representation).
xs: list[float] = [1.0]
push = xs.append
push(2.0)
push(3.0)
print(xs)

s: str = "ab"
up = s.upper
print(up())


class C:
    def __init__(self, v: int) -> None:
        self.v = v
    def get(self) -> int:
        return self.v


c: C = C(7)
g = c.get
print(g())

# Reassignment: follows the binding active at the call site
d: C = C(9)
g = d.get
print(g())

# --- expect ---
# [1.0, 2.0, 3.0]
# AB
# 7
# 9
