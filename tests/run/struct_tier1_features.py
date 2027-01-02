# Wave 34: Tier 1 value struct widening (defaults & kwargs, fixed-size inline arrays,
# c.Struct / ptr[c.Struct] fields, addr(s.f) for scalar/nested/array/ptr fields, @packed/@union).
cimport szstruct as c

struct Inner:
    dx: i32
    dy: i32

struct Config:
    host_id: int = 10
    scale: f32 = 1.5
    enabled: bool = True
    origin: Inner = Inner(3, 4)
    next: ptr[Config] = None

struct Packet:
    hdr: u16
    raw: u8[4]
    vals: f32[3]
    pts: Inner[2]
    links: ptr[Inner][2]

struct WithC:
    tag: u8
    p: c.pair
    pp: ptr[c.pair]
    ps: c.pair[2]

@packed
struct PackedHdr:
    magic: u16
    ver: u8
    length: u32

@union
struct Word:
    i: int
    f: float
    b: u8[8]

@packed
@union
struct PackedWord:
    u: u32
    bytes4: u8[4]

# 1. Default field values and keyword constructor calls
c0 = Config()
print(c0.host_id, c0.scale, c0.enabled, c0.origin.dx, c0.origin.dy, int(c0.next))

c1 = Config(42)
print(c1.host_id, c1.scale, c1.enabled)

c2 = Config(scale=2.25, host_id=7, origin=Inner(9, 10))
print(c2.host_id, c2.scale, c2.origin.dx, c2.origin.dy)

c3 = Config(3, enabled=False, next=addr(c0))
print(c3.host_id, c3.scale, c3.enabled, c3.next.host_id)

# Also keyword constructor on c.Struct
cp = c.pair(b=4.5, a=1.5)
print(cp.a, cp.b)

# 2. Fixed-size inline arrays (scalar u8/f32, nested struct, ptr[struct])
pkt = Packet(hdr=0x1234)
pkt.raw[0] = 5
pkt.raw[3] = 250
pkt.vals[0] = 1.5
pkt.vals[2] = 2.25
pkt.pts[0] = Inner(-7, 8)
pkt.pts[1] = Inner(11, -12)
pkt.links[0] = addr(pkt.pts[1])
print(sizeof(Packet), offsetof(Packet, "raw"), offsetof(Packet, "vals"), offsetof(Packet, "pts"), offsetof(Packet, "links"))
print(pkt.hdr, pkt.raw[0], pkt.raw[1], pkt.raw[3], pkt.vals[0], pkt.vals[1], pkt.vals[2])
print(pkt.pts[0].dx, pkt.pts[0].dy, pkt.pts[1].dx, pkt.pts[1].dy)
print(pkt.links[0].dx, pkt.links[0].dy)

# 3. c.Struct, ptr[c.Struct], and c.Struct[N] fields
wc = WithC(tag=9, p=cp, pp=addr(cp))
wc.ps[0] = c.pair(2.0, 3.0)
wc.ps[1] = c.pair(a=5.0, b=6.0)
print(sizeof(WithC), offsetof(WithC, "p"), offsetof(WithC, "pp"), offsetof(WithC, "ps"))
print(wc.tag, wc.p.a, wc.p.b, wc.pp.a, wc.pp.b, wc.ps[0].a, wc.ps[1].b)

# 4. addr(s.f) for scalar, f32, u8, nested struct field, array field, and ptr field
p_host: ptr[int] = addr(c0.host_id)
p_host[0] = 99
p_scale: ptr[f32] = addr(c0.scale)
p_scale[0] = 3.5
p_en: ptr[bool] = addr(c0.enabled)
p_en[0] = False
p_dx: ptr[i32] = addr(c0.origin.dx)
p_dx[0] = -42
p_next: ptr[ptr[Config]] = addr(c0.next)
p_next[0] = addr(c1)
print(c0.host_id, c0.scale, c0.enabled, c0.origin.dx, c0.next.host_id)

p_raw: ptr[u8] = addr(pkt.raw)
p_raw[1] = 77
print(pkt.raw[1], int(addr(pkt.pts[1].dy)) - int(addr(pkt.pts[1].dx)))

# addr(p.f) via ptr[Struct]
pc2: ptr[Config] = addr(c2)
p_c2_id: ptr[int] = addr(pc2.host_id)
p_c2_id[0] = 123
print(c2.host_id)

# 5. @packed and @union decorators
print(sizeof(PackedHdr), offsetof(PackedHdr, "magic"), offsetof(PackedHdr, "ver"), offsetof(PackedHdr, "length"))
ph = PackedHdr(magic=0xABCD, ver=7, length=0x11223344)
print(ph.magic, ph.ver, ph.length)

w = Word(i=0x01020304)
print(sizeof(Word), offsetof(Word, "i"), offsetof(Word, "f"), offsetof(Word, "b"))
print(w.b[0], w.b[1], w.b[2], w.b[3])
wf = Word(f=1.5)
print(wf.f, wf.i)

pw = PackedWord(u=0x0A0B0C0D)
print(sizeof(PackedWord), pw.bytes4[0], pw.bytes4[1], pw.bytes4[2], pw.bytes4[3])

# --- expect ---
# 10 1.5 True 3 4 0
# 42 1.5 True
# 7 2.25 9 10
# 3 1.5 False 10
# 1.5 4.5
# 56 2 8 20 40
# 4660 5 0 250 1.5 0.0 2.25
# -7 8 11 -12
# 11 -12
# 64 8 24 32
# 9 1.5 4.5 1.5 4.5 2.0 6.0
# 99 3.5 False -42 42
# 77 4
# 123
# 7 0 2 3
# 43981 7 287454020
# 8 0 0 0
# 4 3 2 1
# 1.5 4609434218613702656
# 4 13 12 11 10
