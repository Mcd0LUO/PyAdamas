# addr(struct) passed directly to C: C sees the standard struct layout (two doubles).
cimport clib as c

struct Point:
    x: float
    y: float

p = Point(1.0, 2.0)
print(sizeof(Point))
c.memset(addr(p), 0, 16)
print(p.x)
print(p.y)
p.x = 5.0
c.memset(addr(p), 0, 8)
print(p.x)

# --- expect ---
# 16
# 0.0
# 0.0
# 0.0
