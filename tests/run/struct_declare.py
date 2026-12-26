# "Declaration only" local variable of a value-type struct: allocates a zero-filled payload at declaration,
# semantics match scalars (uninitialized = zero); writing fields afterwards no longer segfaults.


struct Point:
    x: float
    y: float


def declared_then_written() -> float:
    p: Point
    p.x = 1.0
    p.y = 2.0
    return p.x + p.y


def declared_then_read() -> float:
    q: Point
    return q.x


print(declared_then_written())
print(declared_then_read())

# --- expect ---
# 3.0
# 0.0
