# Raw pointer sugar: addr() on containers, cast(), pointer arithmetic,
# ptr[Struct] array indexing, offsetof(), narrow widths, and O2 alias safety.
struct Point:
    x: float
    y: float

struct Pair:
    flag: bool
    val: float

# sizeof / offsetof
print(sizeof(Point), offsetof(Point, "x"), offsetof(Point, "y"))
print(sizeof(Pair), offsetof(Pair, "flag"), offsetof(Pair, "val"))

# list[int] addr(), arithmetic, and alias safety
xs: list[int] = [10, 20, 30, 40]
p: ptr[int] = addr(xs)
p[0] = 99
p1 = p + 1
p1[0] = 200
p2 = 2 + p
p2[0] = 300
print(xs[0], xs[1], xs[2], xs[3])
print((p + 3) - p, (p + 3) - 1 == p + 2, p2 - p)
print(cast(int, p + 1) - cast(int, p))

# list[float] addr() and write-back visibility
fs: list[float] = [1.5, 2.5, 3.5]
pf: ptr[float] = addr(fs)
pf[1] = 9.25
print(fs[0], fs[1], fs[2])

# buffer[float] addr()
bf = buffer(3)
bf[0] = 1.25
bf[2] = 4.75
pb: ptr[float] = addr(bf)
pb[1] = pb[0] + pb[2]
print(bf[0], bf[1], bf[2])

# bytes / str read-only addr()
raw: bytes = b"ABCD"
pr: ptr[u8] = addr(raw)
print(pr[0], (pr + 3)[0], (pr + 3) - pr)
st: str = "XYZ"
ps: ptr[u8] = addr(st)
print(ps[0], ps[1], ps[2])

# Annotated reinterpretation, cast(ptr[U], x), and narrow signed/unsigned loads
scratch: list[int] = [0, 0, 0, 0]
base_i: ptr[int] = addr(scratch)
bp: ptr[u8] = base_i
bp[0] = 255
bp[1] = 128
bp[2] = 1
bp[3] = 2
si8: ptr[i8] = cast(ptr[i8], base_i)
print(bp[0], si8[0], si8[1])

u16p: ptr[u16] = cast(ptr[u16], base_i)
i16p: ptr[i16] = cast(ptr[i16], base_i)
u16p[2] = 65530
print(u16p[2], i16p[2])

i32p: ptr[i32] = cast(ptr[i32], base_i)
u32p: ptr[u32] = cast(ptr[u32], base_i)
i32p[2] = -5
print(i32p[2], u32p[2])

f32p: ptr[f32] = cast(ptr[f32], base_i)
f32p[3] = 1.5
print(f32p[3])

# Round-trip integer address -> ptr[int]
addr_n: int = cast(int, base_i)
rt_p: ptr[int] = cast(ptr[int], addr_n)
rt_p[3] = 123456
print(scratch[3])

# ptr[Struct] array indexing and field mutation
pts: list[int] = [0, 0, 0, 0, 0, 0]
pp: ptr[Point] = cast(ptr[Point], addr(pts))
pp[0].x = 1.0
pp[0].y = 2.0
pp[1].x = 3.5
pp[1].y = 4.5
q: ptr[Point] = pp + 2
q.x = 7.0
q.y = 8.0
print(pp[0].x, pp[0].y, pp[1].x, pp[1].y, pp[2].x, pp[2].y)
print(pp[2] - pp, cast(int, pp + 1) - cast(int, pp))

# Alias safety: local struct and global list
pt = Point(1.0, 2.0)
pt_p: ptr[Point] = addr(pt)
pt_p.x = 42.5
print(pt.x, pt.y)

g_xs: list[int] = [1, 2, 3]
def mutate_global() -> int:
    gp: ptr[int] = addr(g_xs)
    gp[0] = 77
    gp[2] = 88
    return g_xs[0] + g_xs[2]

def mutate_loop(a: list[int]) -> int:
    ap: ptr[int] = addr(a)
    acc: int = 0
    for i in range(len(a)):
        ap[i] = i * 3 + 1
        acc += a[i]
    return acc

loc: list[int] = [0, 0, 0, 0]
print(mutate_global(), g_xs[0], mutate_loop(loc), loc[3])

# --- expect ---
# 16 0 8
# 16 0 8
# 99 200 300 40
# 3 True 2
# 8
# 1.5 9.25 3.5
# 1.25 6.0 4.75
# 65 68 3
# 88 89 90
# 255 -1 -128
# 65530 -6
# -5 4294967291
# 1.5
# 123456
# 1.0 2.0 3.5 4.5 7.0 8.0
# 2 16
# 42.5 2.0
# 165 77 22 10
