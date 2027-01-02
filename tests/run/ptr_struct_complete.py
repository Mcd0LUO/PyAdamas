# Wave 32: complete raw pointer sugar (ptr[Struct]=s, scalar addr, +=/-=, int(p))
# and widened value structs (fixed-width scalars, f32, ptr/ptr[T], nested & forward structs).
struct Point:
    x: float
    y: float

struct Packed:
    b: u8
    s: i8
    h: u16
    sh: i16
    u: u32
    d: i32
    f: f32
    w: u64
    ok: bool
    raw: ptr

struct Outer:
    origin: Inner
    scale: f32

struct Inner:
    dx: i32
    dy: i32

struct Node:
    val: int
    next: ptr[Node]

# Widened struct layout and field round-trips
print(sizeof(Packed), offsetof(Packed, "b"), offsetof(Packed, "h"), offsetof(Packed, "u"), offsetof(Packed, "f"), offsetof(Packed, "w"), offsetof(Packed, "ok"), offsetof(Packed, "raw"))
pk = Packed(255, -5, 65530, -300, 4000000000, -12345, 1.5, 9, True, cast(ptr, 0))
print(pk.b, pk.s, pk.h, pk.sh, pk.u, pk.d, pk.f, pk.w, pk.ok)
pk.s = -120
pk.f = 2.25
print(pk.s, pk.f)

# Forward-declared nested struct and value-copy semantics
inn = Inner(3, 4)
out = Outer(inn, 0.5)
inn.dx = 99
print(sizeof(Outer), offsetof(Outer, "origin"), offsetof(Outer, "scale"))
print(out.origin.dx, out.origin.dy, out.scale)
out.origin = Inner(7, 8)
print(out.origin.dx, out.origin.dy)

# Self-referential pointer field (including None -> 0 unwrap)
n2 = Node(20, None)
n1 = Node(10, addr(n2))
print(n1.val, n1.next.val, int(n1.next.next))

# Whole-struct array assignment p[i] = s (flat, nested, and self-overlap copy)
buf: list[int] = [0, 0, 0, 0, 0, 0]
pp: ptr[Point] = cast(ptr[Point], addr(buf))
p0 = Point(1.25, 2.5)
p1 = Point(3.75, 4.5)
pp[0] = p0
pp[1] = p1
pp[0] = pp[0]
p0.x = 99.0
print(pp[0].x, pp[0].y, pp[1].x, pp[1].y)

obuf: list[int] = [0, 0, 0, 0, 0, 0]
op: ptr[Outer] = cast(ptr[Outer], addr(obuf))
op[0] = out
op[1] = Outer(Inner(11, 22), 3.0)
op[0] = op[0]
print(op[0].origin.dx, op[0].origin.dy, op[0].scale, op[1].origin.dx, op[1].origin.dy, op[1].scale)

# p += i, p -= i, and int(p)
xs: list[int] = [10, 20, 30, 40]
pi: ptr[int] = addr(xs)
base_addr: int = int(pi)
pi += 2
print(pi[0], int(pi) - base_addr)
pi -= 1
print(pi[0], int(pi) - base_addr)

def write_via_ptr(p: ptr[int], v: int) -> None:
    p[0] = v

# addr(x) on local scalar variables (int, float, bool) with pre-store read check
def test_scalar_addr() -> int:
    a: int = 10
    pa: ptr[int] = addr(a)
    old_a: int = a
    pa[0] = 42
    old_a2: int = a
    write_via_ptr(pa, 55)
    bf: float = 1.5
    pbf: ptr[float] = addr(bf)
    pbf[0] = 3.25
    fl: bool = False
    pfl: ptr[bool] = addr(fl)
    pfl[0] = True
    r: int = old_a * 10000 + old_a2 * 100 + a + (1000000 if bf == 3.25 else 0) + (2000000 if fl else 0)
    return r

print(test_scalar_addr())

# buffer_i32 / buffer_f32 preserve 4-byte element pointer types via addr()
bi32 = buffer_i32(3)
bi32[0] = -7
bi32[2] = 9
pbi32: ptr[i32] = addr(bi32)
pbi32[1] = pbi32[0] + pbi32[2]
print(bi32[0], bi32[1], bi32[2], int(pbi32 + 1) - int(pbi32))

bf32 = buffer_f32(2)
bf32[0] = 1.5
pbf32: ptr[f32] = addr(bf32)
pbf32[1] = 2.25
print(bf32[0], bf32[1], int(pbf32 + 1) - int(pbf32))

# --- expect ---
# 48 0 2 8 16 24 32 40
# 255 -5 65530 -300 4000000000 -12345 1.5 9 True
# -120 2.25
# 12 0 8
# 3 4 0.5
# 7 8
# 10 20 0
# 1.25 2.5 3.75 4.5
# 7 8 0.5 11 22 3.0
# 30 16
# 20 8
# 3104255
# -7 2 9 4
# 1.5 2.25 4
