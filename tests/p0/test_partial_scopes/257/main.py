
from functools import partial
def left(a: int, extra: int = 7) -> int:
    return a + extra
def right(a: int, extra: int = 2) -> int:
    return a * extra
p = partial(left, 3)
def inside() -> int:
    p = partial(right, 4)
    return p()
print(p(), inside(), p())

# --- expect ---
# 10 8 10
