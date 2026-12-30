# **dict keyword unpacking in function and constructor calls.
def f(a: int, b: int, *, c: int = 3) -> int:
    return a + b + c


d = {"a": 1, "b": 2}
print(f(**d))
print(f(1, **{"b": 2}))


class C:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def __repr__(self) -> str:
        return "C(" + str(self.x) + ", " + str(self.y) + ")"


print(C(**{"x": 3, "y": 4}))

# --- expect ---
# 6
# 6
# C(3, 4)
