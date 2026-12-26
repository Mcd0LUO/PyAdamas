# Slice copy idiom (for k in range(lo,hi): dst.append(src[k]) -> pa_list_copy_range)
#
# Pin semantic equivalence between batch form and element loop:
#   1. Normal copy: int / float / str / tuple elements, across inline capacity boundaries (8/9/20);
#   2. Loop variable final value: normal end k == hi-1; zero iterations keep original k;
#   3. Slow path: negative index normalization, out-of-bounds IndexError (partial result kept), lo > hi;
#   4. dst == src alias, non-empty dst append, global dst/src, bare list (kind 3) typed,
#      mixed kinds (kind 2) per-element probing;
#   5. Evaluation order: range arg side effects happen before loop body, evaluated once;
#   6. Non-matching shapes fall back to original loop: step 2, two-statement body, tuple source, in try, global k;
#   7. Works in generators; high-frequency heap element create/destroy + GC pressure.
#
# Note: mixed list repr omits quotes on str, unknown lists print as ints -- both are
# pre-existing behavior (unrelated to the idiom, confirmed with non-matching shapes), avoided here.

data = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]

# -- 1. Normal copy, across inline boundary --
def copy_range(src: list[int], lo: int, hi: int) -> list:
    out: list[int] = []
    for k in range(lo, hi):
        out.append(src[k])
    return out

def copy_strs(src: list[str], lo: int, hi: int) -> list:
    out: list[str] = []
    for k in range(lo, hi):
        out.append(src[k])
    return out

c8 = copy_range(data, 0, 8)
c9 = copy_range(data, 1, 10)
data2 = data.copy()
data2.extend(data)
c20 = copy_range(data2, 0, 20)
print(len(c8), c8[0], c8[7])
print(len(c9), c9[0], c9[8])
print(len(c20), c20[9], c20[19])
strs = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]
cs = copy_strs(strs, 2, 9)
print(len(cs), cs[0], cs[6])
floats = [1.5, 2.5, 3.5, 4.5]
cf: list[float] = []
for k in range(0, 4):
    cf.append(floats[k])
print(cf)
tups = [(1, 2), (3, 4), (5, 6)]
ct: list[tuple[int, int]] = []
for k in range(0, 3):
    ct.append(tups[k])
print(ct[0], ct[2], len(ct))

# -- 2. Loop variable final value --
k = 999
out = []
for k in range(2, 6):
    out.append(data[k])
print(k, out)
k = 777
out2 = []
for k in range(5, 5):
    out2.append(data[k])
print(k, len(out2))
out3 = []
for k in range(3, 1):
    out3.append(data[k])
print(k, len(out3))

# -- 3. Slow path: negative index / out of bounds / partial result --
neg = []
for k in range(-3, 2):
    neg.append(data[k])
print(neg)
acc = []
def fill(n: int) -> None:
    for k in range(0, n):
        acc.append(data[k])
try:
    fill(14)
except IndexError:
    print("caught", len(acc), acc[0], acc[9])

# -- 4. Alias / non-empty dst / bare list typing / mixed kinds --
alias = [1, 2, 3]
for k in range(0, 3):
    alias.append(alias[k])
print(alias)
pre = [0]
for k in range(0, 4):
    pre.append(data[k])
print(pre)
def pick(i: int):
    if i % 2 == 0:
        return i
    return "s" + str(i)
mixed = []
for i in range(6):
    mixed.append(pick(i))
bare = []
for k in range(0, 6):
    bare.append(mixed[k])
print(bare[0], bare[2], bare[4], len(bare))
print(bare[1], bare[3], bare[5])

# -- 5. Evaluation order and side effects --
calls = []
def lo():
    calls.append("lo")
    return 1
def hi():
    calls.append("hi")
    return 4
out4 = []
for k in range(lo(), hi()):
    out4.append(data[k])
print(calls, out4)
def bump():
    data.append(99)
    return 3
out5 = []
for k in range(0, bump()):
    out5.append(data[k])
print(out5, len(data))

# -- 6. Non-matching shapes fall back to original loop --
step2 = []
for k in range(0, 8, 2):
    step2.append(data[k])
print(step2)
two = []
tot = 0
for k in range(0, 4):
    two.append(data[k])
    tot += k
print(two, tot)
tup_src = (7, 8, 9)
from_tup = []
for k in range(0, 3):
    from_tup.append(tup_src[k])
print(from_tup)
inner = []
try:
    for k in range(0, 4):
        inner.append(data[k])
except IndexError:
    print("never")
print(inner, k)
for j in range(2, 6):
    acc.append(data[j])
print(j, len(acc))

# -- 7. Generators + high-frequency create/destroy + GC pressure --
def gen():
    out = []
    for k in range(1, 4):
        out.append(data[k])
    yield out
    yield len(out)
g = gen()
got = next(g)
n2 = next(g)
print(len(got), got[0], got[2], n2)
total = 0
i = 0
while i < 4000:
    tmp = copy_strs(strs, 0, 9)
    total += len(tmp[8])
    i += 1
print(total)
keep = ["live"]
i = 0
while i < 8000:
    cyc = copy_strs(strs, 0, 3)
    cyc.append(cyc)
    i += 1
print(keep[0], i)
# --- expect ---
# 8 10 80
# 9 20 100
# 20 100 100
# 7 c i
# [1.5, 2.5, 3.5, 4.5]
# (1, 2) (5, 6) 3
# 5 [30, 40, 50, 60]
# 777 0
# 777 0
# [80, 90, 100, 10, 20]
# caught 10 10 100
# [1, 2, 3, 1, 2, 3]
# [0, 10, 20, 30, 40]
# 0 2 4 6
# s1 s3 s5
# ['lo', 'hi'] [20, 30, 40]
# [10, 20, 30] 11
# [10, 30, 50, 70]
# [10, 20, 30, 40] 6
# [7, 8, 9]
# [10, 20, 30, 40] 3
# 5 14
# 3 20 40 3
# 4000
# live 8000
