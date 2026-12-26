# pyadamas: vect
# AVX2 4-lane boundary/guard regression (integer path).
# 4-lane loop reads 4 adjacent i64 (32-byte load) and writes 4 each iteration; guard runs once
# in preheader (coef*(n-1)+inv+off < len), so the last group of 4 lanes landing exactly at array end
# must not go out of bounds. Uses **exact-length** arrays to push 4-lane loop to boundary, then one element
# shorter to verify out-of-bounds still throws IndexError at scalar timing (no read-before-write).
# Also covers: same-object alias (only same offset vectorizes, different offset scalar), negative base scalar,
# float path unaffected.


def mk(n: int) -> list[int]:
    a: list[int] = []
    for i in range(n):
        a.append((i * 5 + 1) % 7 - 3)
    return a


def zero(n: int) -> list[int]:
    a: list[int] = []
    for i in range(n):
        a.append(0)
    return a


# exact-length int map: out[j] = a[j]*2+1, n from 4 to 9 (each n has at least one 4-lane)
def imap_exact(a: list[int], out: list[int], n: int) -> None:
    for j in range(n):
        out[j] = a[j] * 2 + 1


# exact-length int reduction
def idot_exact(a: list[int], b: list[int], n: int) -> int:
    s = 0
    for j in range(n):
        s += a[j] * b[j]
    return s


# in-place map (same object, same offset): vectorized only when inv equal at runtime
def imul_inplace(a: list[int], n: int) -> None:
    for j in range(n):
        a[j] = a[j] * a[j] - 1


# same object different offset: cross-iteration dependence, must stay scalar
def ishift(a: list[int], n: int) -> None:
    for j in range(n):
        a[j] = a[j + 1] + 1


# strided load (coef 2/3) + exact length
def istride(a: list[int], out: list[int], n: int) -> None:
    for j in range(n):
        out[j] = a[2 * j] * 3 - a[3 * j + 2]


def fmap(a: list[float], out: list[float], n: int) -> None:
    for j in range(n):
        out[j] = a[j] * 2.0 + 1.0


def mkf(n: int) -> list[float]:
    a: list[float] = []
    for i in range(n):
        a.append(float(i) * 0.25)
    return a


# -- exact length: 4-lane loop runs to array end --
for n in (4, 5, 6, 7, 8, 9):
    a = mk(n)
    out = zero(n)
    imap_exact(a, out, n)
    print("exact", n, out, idot_exact(a, a, n))

# n < 4: 4-lane does not start, 2-lane/scalar takes over, output must match
for n in (0, 1, 2, 3):
    a = mk(n)
    out = zero(n)
    imap_exact(a, out, n)
    print("small", n, out, idot_exact(a, a, n))

# -- out of bounds: array one element shorter than n. Guard must fail (prefer scalar), IndexError timing unchanged,
#    prefix written before exception matches scalar path --
for n in (4, 5, 8):
    a = mk(n - 1)
    out = zero(n)
    try:
        imap_exact(a, out, n)
        print("oob", n, "no error", out)
    except IndexError:
        print("oob", n, "IndexError", out)

# strided load out of bounds: coef=2 last lane index is 2*(n-1), array exactly one short
for n in (4, 5, 6):
    a = mk(2 * n - 1)
    out = zero(n)
    try:
        istride(a, out, n)
        print("soob", n, "no error", out)
    except IndexError:
        print("soob", n, "IndexError", out)

# -- alias: same-object in-place map (vectorized) vs same object different offset (must be scalar) --
for n in (4, 5, 8):
    a = mk(n)
    imul_inplace(a, n)
    print("inpl", n, a)

for n in (4, 5, 8):
    a = mk(n + 1)
    ishift(a, n)
    print("shift", n, a)

# exact length + stride (gather 4-lane packing reads element at off+3*coef)
for n in (4, 5, 6, 7):
    a = mk(3 * n + 4)
    out = zero(n)
    istride(a, out, n)
    print("strd", n, out)

# -- float path (SSE2 2-lane, unchanged) --
for n in (4, 5, 8):
    f = mkf(n)
    fo = [0.0] * n
    fmap(f, fo, n)
    print("fmap", n, fo)

# --- expect ---
# exact 4 [-3, 7, 3, -1] 15
# exact 5 [-3, 7, 3, -1, -5] 24
# exact 6 [-3, 7, 3, -1, -5, 5] 28
# exact 7 [-3, 7, 3, -1, -5, 5, 1] 28
# exact 8 [-3, 7, 3, -1, -5, 5, 1, -3] 32
# exact 9 [-3, 7, 3, -1, -5, 5, 1, -3, 7] 41
# small 0 [] 0
# small 1 [-3] 4
# small 2 [-3, 7] 13
# small 3 [-3, 7, 3] 14
# oob 4 IndexError [-3, 7, 3, 0]
# oob 5 IndexError [-3, 7, 3, -1, 0]
# oob 8 IndexError [-3, 7, 3, -1, -5, 5, 1, 0]
# soob 4 IndexError [-7, 1, 0, 0]
# soob 5 IndexError [-7, 1, -12, 0, 0]
# soob 6 IndexError [-7, 1, -12, 0, 0, 0]
# inpl 4 [3, 8, 0, 0]
# inpl 5 [3, 8, 0, 0, 8]
# inpl 8 [3, 8, 0, 0, 8, 3, -1, 3]
# shift 4 [4, 2, 0, -2, -3]
# shift 5 [4, 2, 0, -2, 3, 2]
# shift 8 [4, 2, 0, -2, 3, 1, -1, 4, 3]
# strd 4 [-7, 1, -12, 3]
# strd 5 [-7, 1, -12, 3, 11]
# strd 6 [-7, 1, -12, 3, 11, -2]
# strd 7 [-7, 1, -12, 3, 11, -2, 6]
# fmap 4 [1.0, 1.5, 2.0, 2.5]
# fmap 5 [1.0, 1.5, 2.0, 2.5, 3.0]
# fmap 8 [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5]
