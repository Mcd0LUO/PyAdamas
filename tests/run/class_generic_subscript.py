# 0.565: subscripting a class name is generic parameters; still constructible after erasure (no real generics).


class Box:
    def __init__(self, v: int) -> None:
        self.v = v

b = Box[int](3)
print(b.v)

# --- expect ---
# 3
