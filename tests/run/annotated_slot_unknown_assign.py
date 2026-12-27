# An explicitly annotated slot receiving unknown and coercing still passes arguments as the declared type, no unknown downgrade.
def f(v: float) -> float:
    return v + 1.0


def g(value) -> float:
    v: float = 0.0
    if isinstance(value, bool):
        v = 1.0 if value else 0.0
    elif isinstance(value, int):
        v = float(value)
    elif isinstance(value, float):
        v = value
    else:
        raise TypeError("bad")
    return f(v)


class Box:
    def set(self, value) -> float:
        return g(value)


b = Box()
print(g(True), g(2), g(3.5), b.set(4))

# --- expect ---
# 2.0 3.0 4.5 5.0
