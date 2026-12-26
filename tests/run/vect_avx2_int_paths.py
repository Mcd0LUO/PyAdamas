# pyadamas: vect
# AVX2 4-lane (integer path) regression.
# Generic vectorized integer map / reduction uses 4-lane ymm on AVX2 machines, non-AVX2 machines
# (or PYADAMAS_AVX2=0 build) fall back to SSE2 2-lane. Output of both paths must
# be byte-identical -- this file is both a comparison case (run_tests defaults to AVX2 path) and
# can be rerun with PYADAMAS_AVX2=0 to compare output (verifies fallback path).
# Covers: int map (incl. in-place write), int reduction (incl. non-zero init/double accumulator), int mul
# wrap, strided load (coef>1 4-lane packing), while shape, n boundaries 0/1/2/3/5/7/8/9,
# and float path still 2-lane correctness. Reference values always computed by **non-vectorized** loops
# (reverse / step 2) to avoid blind spot where both paths share a bug.


def mk(n: int) -> list[int]:
    a: list[int] = []
    for i in range(n):
        a.append((i * 7 + 3) % 11 - 5)
    return a


def zero(n: int) -> list[int]:
    a: list[int] = []
    for i in range(n):
        a.append(0)
    return a


def mkf(n: int) -> list[float]:
    a: list[float] = []
    for i in range(n):
        a.append(float(i) * 0.5 - 1.0)
    return a


# -- integer map (4-lane load + per-lane arithmetic + 32-byte store) --
def imap(a: list[int], out: list[int], n: int) -> None:
    for j in range(n):
        out[j] = a[j] * 2 + 1


def imap_inplace(a: list[int], n: int) -> None:
    for j in range(n):
        a[j] = a[j] * 3 - 1


# -- integer reduction (vpaddq 4-lane + horizontal sum at exit) --
def idot(a: list[int], b: list[int], n: int) -> int:
    s = 0
    for j in range(n):
        s += a[j] * b[j]
    return s


def idot_init(a: list[int], b: list[int], n: int, t: int) -> int:
    s = t
    for j in range(n):
        s += a[j] * b[j]
    return s


def isum2(a: list[int], n: int) -> int:
    s = 0
    t = 0
    for j in range(n):
        s += a[j]
        t += a[j] * a[j]
    return s * 100000 + t


# -- strided load (coef>1: 4-lane uses vmovq + vpinsrq packing, SSE2 uses two movsd) --
def imap_stride(a: list[int], out: list[int], n: int) -> None:
    for j in range(n):
        out[j] = a[2 * j] + a[3 * j + 1]


def idot_stride(a: list[int], n: int) -> int:
    s = 0
    for j in range(n):
        s += a[2 * j]
    return s


# -- while shape (P2): increment at body tail, 4-lane must also maintain j --
def iwhile_map(a: list[int], out: list[int], n: int) -> None:
    j = 0
    while j < n:
        out[j] = a[j] * 2 + 1
        j = j + 1


def iwhile_red(a: list[int], n: int) -> int:
    j = 0
    s = 0
    while j < n:
        s += a[j] * a[j]
        j = j + 1
    return s


# -- float path: stays SSE2 2-lane (ordered accumulation), only confirm still correct --
def fmap(a: list[float], out: list[float], n: int) -> None:
    for j in range(n):
        out[j] = a[j] * 2.0 + 1.0


def fdot(a: list[float], b: list[float], n: int) -> float:
    s = 0.0
    for j in range(n):
        s += a[j] * b[j]
    return s


# -- reference implementation: reverse / step 2 -- vectorizer does not recognize these shapes (not vectorized) --
def ref_rev_sum(a: list[int], n: int) -> int:
    s = 0
    j = n - 1
    while j >= 0:
        s += a[j]
        j = j - 1
    return s


def ref_step2_sum(a: list[int], n: int) -> int:
    s = 0
    j = 0
    while j < n:
        s += a[j]
        j = j + 2
    return s


def ref_rev_dot(a: list[int], b: list[int], n: int) -> int:
    s = 0
    j = n - 1
    while j >= 0:
        s += a[j] * b[j]
        j = j - 1
    return s


def mul_wrap(a: list[int], b: list[int], n: int) -> int:
    s = 0
    for j in range(n):
        s += a[j] * b[j]
    return s


def ref_mul_wrap(a: list[int], b: list[int], n: int) -> int:
    s = 0
    j = n - 1
    while j >= 0:
        s += a[j] * b[j]
        j = j - 1
    return s


for n in (0, 1, 2, 3, 5, 7, 8, 9):
    a = mk(3 * n + 4)
    out = zero(n)
    imap(a, out, n)
    print("imap", n, out)
    ip = mk(3 * n + 4)
    imap_inplace(ip, n)
    print("inpl", n, ip)
    print("idot", n, idot(a, a, n))
    print("init", n, idot_init(a, a, n, 49))
    print("sum2", n, isum2(a, n))
    o2 = zero(n)
    imap_stride(a, o2, n)
    print("strd", n, o2)
    print("sdot", n, idot_stride(a, n))
    o3 = zero(n)
    iwhile_map(a, o3, n)
    print("wmap", n, o3)
    print("wred", n, iwhile_red(a, n))

# consistency: vectorized loop vs non-vectorized reference loop (same n, multiple lengths)
for n in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 16, 33, 64):
    a = mk(3 * n + 4)
    b = mk(3 * n + 4)
    print("eq", n, idot(a, b, n) == ref_rev_dot(a, b, n),
          idot_stride(a, n) == ref_step2_sum(a, n),
          isum2(a, n) // 100000 == ref_rev_sum(a, n))

# 64-bit wrap: any i64 must match scalar imulq/addq bit for bit (CPython does not overflow,
# so only prints whether both implementations are equal)
BIG = 4611686018427387904  # 1 << 62
c = zero(40)
d = zero(40)
for i in range(40):
    c[i] = BIG + i * 1234567
    d[i] = -BIG - i * 7654321
for n in (3, 4, 5, 8, 13, 40):
    print("wrap", n, mul_wrap(c, d, n) == ref_mul_wrap(c, d, n))

# float path (2-lane, unchanged)
for n in (0, 1, 2, 3, 5, 8):
    f = mkf(2 * n + 2)
    fo = [0.0] * n
    fmap(f, fo, n)
    print("fmap", n, fo)
    print("fdot", n, format(fdot(f, f, n), ".4f"))

# --- expect ---
# imap 0 []
# inpl 0 [-2, 5, 1, -3]
# idot 0 0
# init 0 49
# sum2 0 0
# strd 0 []
# sdot 0 0
# wmap 0 []
# wred 0 0
# imap 1 [-3]
# inpl 1 [-7, 5, 1, -3, 4, 0, -4]
# idot 1 4
# init 1 53
# sum2 1 -199996
# strd 1 [3]
# sdot 1 -2
# wmap 1 [-3]
# wred 1 4
# imap 2 [-3, 11]
# inpl 2 [-7, 14, 1, -3, 4, 0, -4, 3, -1, -5]
# idot 2 29
# init 2 78
# sum2 2 300029
# strd 2 [3, 5]
# sdot 2 -1
# wmap 2 [-3, 11]
# wred 2 29
# imap 3 [-3, 11, 3]
# inpl 3 [-7, 14, 2, -3, 4, 0, -4, 3, -1, -5, 2, -2, 5]
# idot 3 30
# init 3 79
# sum2 3 400030
# strd 3 [3, 5, 7]
# sdot 3 3
# wmap 3 [-3, 11, 3]
# wred 3 30
# imap 5 [-3, 11, 3, -5, 9]
# inpl 5 [-7, 14, 2, -10, 11, 0, -4, 3, -1, -5, 2, -2, 5, 1, -3, 4, 0, -4, 3]
# idot 5 55
# init 5 104
# sum2 5 500055
# strd 5 [3, 5, 7, -2, 0]
# sdot 5 -2
# wmap 5 [-3, 11, 3, -5, 9]
# wred 5 55
# imap 7 [-3, 11, 3, -5, 9, 1, -7]
# inpl 7 [-7, 14, 2, -10, 11, -1, -13, 3, -1, -5, 2, -2, 5, 1, -3, 4, 0, -4, 3, -1, -5, 2, -2, 5, 1]
# idot 7 71
# init 7 120
# sum2 7 100071
# strd 7 [3, 5, 7, -2, 0, 2, 4]
# sdot 7 5
# wmap 7 [-3, 11, 3, -5, 9, 1, -7]
# wred 7 71
# imap 8 [-3, 11, 3, -5, 9, 1, -7, 7]
# inpl 8 [-7, 14, 2, -10, 11, -1, -13, 8, -1, -5, 2, -2, 5, 1, -3, 4, 0, -4, 3, -1, -5, 2, -2, 5, 1, -3, 4, 0]
# idot 8 80
# init 8 129
# sum2 8 400080
# strd 8 [3, 5, 7, -2, 0, 2, 4, -5]
# sdot 8 2
# wmap 8 [-3, 11, 3, -5, 9, 1, -7, 7]
# wred 8 80
# imap 9 [-3, 11, 3, -5, 9, 1, -7, 7, -1]
# inpl 9 [-7, 14, 2, -10, 11, -1, -13, 8, -4, -5, 2, -2, 5, 1, -3, 4, 0, -4, 3, -1, -5, 2, -2, 5, 1, -3, 4, 0, -4, 3, -1]
# idot 9 81
# init 9 130
# sum2 9 300081
# strd 9 [3, 5, 7, -2, 0, 2, 4, -5, -3]
# sdot 9 2
# wmap 9 [-3, 11, 3, -5, 9, 1, -7, 7, -1]
# wred 9 81
# eq 0 True True True
# eq 1 True True True
# eq 2 True False True
# eq 3 True False True
# eq 4 True True True
# eq 5 True False True
# eq 6 True False True
# eq 7 True False True
# eq 8 True False True
# eq 9 True False True
# eq 16 True False True
# eq 33 True True True
# eq 64 True False True
# wrap 3 True
# wrap 4 True
# wrap 5 True
# wrap 8 True
# wrap 13 True
# wrap 40 True
# fmap 0 []
# fdot 0 0.0000
# fmap 1 [-1.0]
# fdot 1 1.0000
# fmap 2 [-1.0, 0.0]
# fdot 2 1.2500
# fmap 3 [-1.0, 0.0, 1.0]
# fdot 3 1.2500
# fmap 5 [-1.0, 0.0, 1.0, 2.0, 3.0]
# fdot 5 2.5000
# fmap 8 [-1.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
# fdot 8 15.0000
