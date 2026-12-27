# Integer loop optimization misc: bounds elimination, bounds derivation, deduplication

# Integer loop BCE regression (0.335, PYADAMAS_LOOP_OPT): affine IV subscript cloned loop.
# matmul shape (idx = invariant offset + IV) + pure IV subscript + copy-slot chains; many N values (odd, 1, 0).
# Guard passes -> unchecked clone; output compared with CPython.
def mm(a: list[int], b: list[int], c: list[int], n: int) -> None:
    for i in range(n):
        for k in range(n):
            aik = a[i * n + k]
            if aik != 0:
                for j in range(n):
                    c[i * n + j] += aik * b[k * n + j]

def mk(n: int, seed: int) -> list[int]:
    out = []
    for i in range(n * n):
        out.append((i * seed + 3) % 11)
    return out

def total(c: list[int]) -> int:
    t = 0
    for v in c:
        t += v
    return t

for n in (7, 4, 1, 0, 3):
    a = mk(n, 7)
    b = mk(n, 5)
    c = []
    for _ in range(n * n):
        c.append(0)
    mm(a, b, c, n)
    print(n, total(c))

# Pure IV subscript + copy slot: s[i] = s[i] * 2 + i (store and read at the same address)
def dbl(s: list[int], n: int) -> None:
    for i in range(n):
        s[i] = s[i] * 2 + i

s = []
for i in range(9):
    s.append(i)
dbl(s, 9)
print(s)

# Offset is a runtime invariant (not a constant): base = off + j
def shift(a: list[int], off: int, n: int) -> int:
    t = 0
    for j in range(n):
        t += a[off + j]
    return t

a = []
for i in range(20):
    a.append(i * i)
print(shift(a, 5, 10))
print(shift(a, 0, 20))

# BCE correctness gate (0.335): guard failure must fall back to the checked loop; IndexError semantics/timing unchanged.
# Covers: short len (out of range mid-way, side effects already happened), negative offset (Python wraparound), zero iterations,
# out of range on the first round, offset overflow (max wraparound detection), bound as a runtime variable.
def try_idx(a: list[int], n: int) -> str:
    seen = []
    try:
        for i in range(n):
            seen.append(a[i])
    except IndexError:
        return "IE after " + str(len(seen))
    return "ok " + str(len(seen))

# len=3, bound=5: the 4th round is out of range; the first 3 side effects already happened
print(try_idx([10, 20, 30], 5))
# Out of range on the first round (empty table)
print(try_idx([], 3))
# Zero iterations: no throw
print(try_idx([], 0))
print(try_idx([1], 0))

# Negative offset: idx = i - 2, Python negative index wraparound (guard off>=0 fails -> original loop)
def neg_off(a: list[int], n: int) -> int:
    t = 0
    for i in range(n):
        t += a[i - 2]
    return t
print(neg_off([1, 2, 3, 4, 5], 4))

# Negative constant subscript immediately (affine off is a negative constant)
def neg_const(a: list[int], n: int) -> int:
    t = 0
    for i in range(n):
        t += a[-1]
    return t
print(neg_const([7, 8, 9], 3))

# Offset near INT64_MAX: max = (bound-1)+off wraps -> guard must fail
def huge_off(a: list[int], off: int, n: int) -> str:
    try:
        t = 0
        for j in range(n):
            t += a[off + j]
        return "ok " + str(t)
    except IndexError:
        return "IE"
print(huge_off([1, 2, 3], 9223372036854775806, 2))
print(huge_off([1, 2, 3], 9223372036854775807, 1))

# bound is a runtime variable larger than len: out of range mid-way
def var_bound(a: list[int], b: int) -> str:
    cnt = 0
    try:
        for i in range(b):
            cnt += a[i]
    except IndexError:
        return "IE " + str(cnt)
    return "ok " + str(cnt)
print(var_bound([5, 5, 5], 6))
print(var_bound([5, 5, 5], 3))
print(var_bound([5, 5, 5], 0))

# Store out-of-range timing: throws before overwriting, table content unchanged (str(list) is outside the subset, build per element)
def show(a: list[int]) -> str:
    s = "["
    i = 0
    while i < 3:
        s += str(a[i])
        if i < 2:
            s += ", "
        i += 1
    return s + "]"

def store_ie(a: list[int], n: int) -> str:
    try:
        for i in range(n):
            a[i] = i * 10
    except IndexError:
        return "IE " + show(a)
    return "ok " + show(a)
print(store_ie([0, 0, 0], 5))

# Three-candidate loop (above the amortization threshold): guard failure falls back, IndexError timing unchanged
def three(a: list[int], b: list[int], n: int) -> str:
    t = 0
    try:
        for i in range(n):
            t += a[i] + b[i] + a[i]
    except IndexError:
        return "IE " + str(t)
    return "ok " + str(t)
print(three([1, 2, 3], [10, 20, 30], 5))
print(three([1, 2, 3], [10, 20, 30], 3))
print(three([1, 2, 3], [10, 20, 30], 0))
print(three([], [], 2))

# Constant bound >= 8 (above threshold) and < 8 (skipped): out-of-range timing must both stay unchanged
def const_bound(a: list[int]) -> str:
    t = 0
    try:
        for i in range(10):
            t += a[i] + a[i]
    except IndexError:
        return "IE " + str(t)
    return "ok " + str(t)
print(const_bound([1, 2, 3, 4, 5]))
print(const_bound([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]))

# Same-block load dedup regression (0.335, PYADAMAS_LOOP_OPT bit2): duplicate load.slot / load.global hoisted by LICM
# keep semantics after merging (nqueens row shape + global reads).
G = 7

def f(row: int, n: int) -> int:
    t = 0
    for c in range(n):
        t += row + c
        t += row - c
        t += row * 2
    return t + G

print(f(5, 4))
print(f(0, 0))
print(f(-3, 6))

# Global read several times in the loop (call-free loop -> LICM hoist + dedup)
def h(n: int) -> int:
    t = 0
    for i in range(n):
        t += G
        t += G * i
    return t
print(h(5))

# Slot written in the loop: dedup must not merge across a write
def w(n: int) -> int:
    x = 1
    t = 0
    for i in range(n):
        t += x
        x = x + 1
        t += x
    return t
print(w(5))

# --- expect ---
# 7 8694
# 4 1584
# 1 9
# 0 0
# 3 681
# [0, 3, 6, 9, 12, 15, 18, 21, 24]
# 985
# 2470
# IE after 3
# IE after 0
# ok 0
# ok 0
# 12
# 27
# IE
# IE
# IE 15
# ok 15
# ok 0
# IE [0, 10, 20]
# IE 72
# ok 72
# ok 0
# IE 0
# IE 30
# ok 110
# 87
# 7
# -65
# 105
# 35
