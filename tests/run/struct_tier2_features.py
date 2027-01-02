# Wave 35: Tier 2 value struct widening (Go-style static methods + receiver sugar,
# and field-by-field == / != including nested structs, inline arrays, f32, NaN, -0.0, packed, ptr).
cimport szstruct as c

struct Vec2:
    x: float
    y: float

    def zero() -> Vec2:
        return Vec2(0.0, 0.0)

    def make(x: float, y: float = 0.0) -> Vec2:
        return Vec2(x, y)

    def dot(a: Vec2, b: Vec2) -> float:
        return a.x * b.x + a.y * b.y

    def add(a: Vec2, b: Vec2) -> Vec2:
        return Vec2(a.x + b.x, a.y + b.y)

    def scale_in_place(p: ptr[Vec2], k: float) -> None:
        p.x *= k
        p.y *= k

    def bump_copy(v: Vec2, dx: float) -> Vec2:
        v.x += dx
        return v

struct Inner:
    a: i32
    b: f32

struct Packet:
    tag: u8
    vals: i32[3]
    inners: Inner[2]
    cp: c.pair

struct Other:
    x: float
    y: float

@packed
struct Packed2:
    tag: u8
    n: u32

struct Link:
    val: int
    next: ptr[Link]

# 1. Go-style static struct methods + keyword/default args
z = Vec2.zero()
v1 = Vec2.make(3.0, y=4.0)
v2 = Vec2.make(5.0)
print(z.x, z.y, v1.x, v1.y, v2.x, v2.y)
print(Vec2.dot(v1, v2))

# Receiver sugar matching param 0 type (value copy for Vec2, pointer for ptr[Vec2])
v3 = v1.add(v2)
print(v3.x, v3.y)
v4 = v1.bump_copy(10.0)
print(v1.x, v4.x)
pv1: ptr[Vec2] = addr(v1)
pv1.scale_in_place(2.0)
print(v1.x, v1.y)
Vec2.scale_in_place(addr(v2), 3.0)
print(v2.x, v2.y)

# 2. Field-by-field equality / inequality (distinct heap copies compare equal!)
a = Vec2(1.5, 2.5)
b = Vec2(1.5, 2.5)
d = Vec2(1.5, 3.0)
print(a == b, a != b, a == d, a != d)

# -0.0 == +0.0 and NaN != NaN
neg0 = Vec2(-0.0, 1.0)
pos0 = Vec2(0.0, 1.0)
nan_v = Vec2(0.0 / 0.0, 1.0)
print(neg0 == pos0, nan_v == nan_v, nan_v != nan_v)

# Distinct struct types & None
o = Other(1.5, 2.5)
print(a == o, a != o, a == None, a != None)

# Nested structs + inline scalar/struct arrays + c.Struct
p1 = Packet(tag=7, cp=c.pair(2.0, 3.0))
p1.vals[0] = 1
p1.vals[1] = -2
p1.vals[2] = 3
p1.inners[0] = Inner(10, 1.5)
p1.inners[1] = Inner(20, 2.5)
p2 = Packet(tag=7, cp=c.pair(2.0, 3.0))
p2.vals[0] = 1
p2.vals[1] = -2
p2.vals[2] = 3
p2.inners[0] = Inner(10, 1.5)
p2.inners[1] = Inner(20, 2.5)
print(p1 == p2, p1 != p2)
p2.vals[2] = 4
print(p1 == p2, p1 != p2)
p2.vals[2] = 3
p2.inners[1].b = 2.25
print(p1 == p2, p1 != p2)

# Packed struct and pointer fields (compare pointer address)
pk1 = Packed2(3, 99)
pk2 = Packed2(3, 99)
pk3 = Packed2(3, 100)
print(pk1 == pk2, pk1 == pk3)

l0 = Link(1, None)
l1 = Link(2, addr(l0))
l2 = Link(2, addr(l0))
l3 = Link(2, None)
print(l1 == l2, l1 == l3)

# --- expect ---
# 0.0 0.0 3.0 4.0 5.0 0.0
# 15.0
# 8.0 4.0
# 3.0 13.0
# 6.0 8.0
# 15.0 0.0
# True False False True
# True False True
# False True False True
# True False
# False True
# False True
# True False
# True False
