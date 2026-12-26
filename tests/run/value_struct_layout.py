# Value-type struct: C-compatible layout, field read/write, construction, sizeof, addr and value semantics.
struct Point:
    x: float
    y: float

struct Flags:
    on: bool
    code: int

p = Point(1.0, 2.0)
print(p.x)
print(p.y)
print(sizeof(Point))
print(sizeof(p))

# Value semantics: q gets an independent copy
q = p
q.x = 9.0
print(p.x)
print(q.x)

# Parameters and returns also copy by value
def shift(v: Point, dx: float) -> Point:
    v.x = v.x + dx
    return v

r = shift(p, 1.5)
print(p.x)
print(r.x)

# addr yields ptr[Point]; field access auto-dereferences
a = addr(p)
a.y = 7.0
print(p.y)

# bool field takes 1 byte, padded to 8 before placing int
print(sizeof(Flags))
f = Flags(True, 3)
print(f.on)
print(f.code)
f.on = False
print(f.on)

# Local struct inside a function and compound assignment
def make() -> Point:
    t = Point(3.0, 4.0)
    t.x += 1.0
    return t

m = make()
print(m.x)
print(m.y)

p.x += 0.5
print(p.x)

# --- expect ---
# 1.0
# 2.0
# 16
# 16
# 1.0
# 9.0
# 1.0
# 2.5
# 7.0
# 16
# True
# 3
# False
# 4.0
# 4.0
# 1.5
