# 248_p3_shadow_tag -- 0.327 P3 first stage: shadow tags follow values + float box in-place reuse
#
# In gated modules (with unknown dynamic arithmetic), unknown scalar slots/globals/vregs carry parallel tags:
# probe-free RC, dynamic operators dispatch by tag, accumulator float boxes reuse in place (rc==1 check).
# Once the tag is lost (containers without bitmaps / fields / parameters / generators) it always falls back to probes; correctness does not depend on tags.
# Covers:
#   1) Accumulator reuse hit: acc = acc + x loops (int/float mixed), values correct;
#   2) Reuse safety boundaries: aliasing an old value (y = acc; acc = acc+1; print(y) must be the old value),
#      shared boxes (list elements with rc>=2 are not reused, elements not rewritten), acc = acc + acc;
#   3) Constant cached boxes (rc>=2) are not rewritten by reuse;
#   4) Heterogeneous list traversal + isinstance + accumulation (u1 shape, bitmap kept alive);
#   5) Tag fallback: dict values (val_own=2 probe), object parameters/returns, class fields,
#      generator yield unknown (resume has no tag);
#   6) Unary negation reuse, // % / mixed arithmetic, comparison, str concatenation;
#   7) Subscript writes of unknown values (kind2 bitmap maintained precisely) + negative-index/out-of-range cold paths.
# All compared with CPython first then expect pinned; O0/O1/O2 output identical.

# -- 1) Accumulator reuse hit --
xs: list[object] = [1, 2.5, 3, 4.5, 7]
acc: object = 0
i: int = 0
while i < 20:
    acc = acc + xs[i % 5]
    if xs[i % 5] == 2.5:
        acc = acc + 0.5
    i = i + 1
print(acc)

# -- 2) Reuse safety boundaries --
# Old-value alias: y and acc share one box (rc>=2) -> not reused, y keeps the old value.
y: object = acc
acc = acc + 1
print(y)
print(acc)
# List element box rc>=2: a is borrowed from the list and a+1 must not rewrite the list element.
a: object = xs[1]
b: object = a + 10
print(a)
print(xs[1])
print(b)
# acc = acc + acc: same vreg used twice -> not reused, value correct.
acc2: object = 1.5
acc2 = acc2 + acc2
print(acc2)
acc2 = acc2 + acc2
print(acc2)

# -- 3) Constant cached boxes not rewritten --
c1: object = 1.25
c2: object = 1.25
c1 = c1 + 1
print(c1)
print(c2)

# -- 4) Heterogeneous list traversal + isinstance + accumulation (u1 shape) --
ys: list[object] = []
k: int = 0
while k < 30:
    ys.append(1.5)
    ys.append(k)
    k = k + 1
total: object = 0.0
nf: int = 0
for v in ys:
    if isinstance(v, float):
        total = total + v
        nf = nf + 1
print(total)
print(nf)
print(len(ys))

# -- 5) Tag fallback paths --
# dict values: val_own=2, no tag on read -> probe fallback.
d: dict[str, object] = {"f": 2.5, "i": 4, "s": "x"}
t: object = 0
for key in d:
    t = t + d[key] if key != "s" else t
print(t)
print(d["f"] * 2)
print(d["i"] // 3)
print(d["i"] % 3)

# object parameters/returns: tags do not cross the call boundary (first stage), probe fallback.
# Store the result in an object slot then print (same as 247): the direct print(call) shape hits
# the pre-existing 0.325 baseline unknown call-result ownership hole (leaks 144B/2obj in both baseline and this branch,
# IR identical); out of scope for this stage.
def bump(x: object, n: int) -> object:
    r: object = x
    j: int = 0
    while j < n:
        r = r + 1
        j = j + 1
    return r
v1: object = bump(2.5, 3)
print(v1)
v2: object = bump(1.5, 4)
print(v2)

# Class fields: unknown field load has no tag -> probe fallback.
class Box:
    v: object
    def __init__(self, v: object):
        self.v = v
bx = Box(3.5)
print(bx.v + 1)
bx.v = bx.v + 0.5
print(bx.v)

# Generator yield unknown: resume has no tag, probe fallback.
# Note: polymorphic yield (float+int+str mixed) is a pre-existing 0.325 baseline boundary
# (after yield type unification, heterogeneous values are not coerced; baseline and this branch output is identical),
# out of this test's scope; a homogeneous float yield covers the fallback path here.
def gen():
    yield 1.5
    yield 2.5
g = gen()
print(next(g))
print(next(g))

# -- 6) Unary negation / mixed arithmetic / comparison / str concatenation --
neg: object = 2.5
neg = -neg
print(neg)
neg = -neg
print(neg)
print(xs[0] / 2)
print(xs[1] // 1.0)
print(xs[1] % 2.0)
print(xs[0] < xs[1])
print(xs[1] >= 2.5)
print(xs[0] == 1.0)
print(xs[2] != 3)
s1: object = "ab"
s2: object = "cd"
print(s1 + s2)
print(int(xs[1]))
print(float(xs[0]))

# -- 7) Subscript write unknown + cold paths --
zs: list[object] = [1, 2, 3]
w: object = 9.5
zs[1] = w
print(zs)
print(zs[-1])
zs[-2] = 7
print(zs)
print(zs[0] + zs[1])


# --- expect ---
# 74.0
# 74.0
# 75.0
# 2.5
# 2.5
# 12.5
# 3.0
# 6.0
# 2.25
# 1.25
# 45.0
# 30
# 60
# 6.5
# 5.0
# 1
# 1
# 5.5
# 5.5
# 4.5
# 4.0
# 1.5
# 2.5
# -2.5
# 2.5
# 0.5
# 2.0
# 0.5
# True
# True
# True
# False
# abcd
# 2
# 1.0
# [1, 9.5, 3]
# 3
# [1, 7, 3]
# 8
