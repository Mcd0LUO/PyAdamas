# Annotated class-body fields referencing each other (ctor reuses class-body evaluation, no recompute)
class C:
    x: int = 5
    y: int = x + 1
    z: int = x * 2

c = C()
print(c.x, c.y, c.z)

# --- expect ---
# 5 6 10
